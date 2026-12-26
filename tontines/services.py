"""
Logique métier de CotiTrack.

Toutes les opérations qui modifient l'état d'une tontine passent par ce
module : il vérifie les règles, écrit dans une transaction et ajoute une
entrée au journal d'audit. Les vues ne font qu'appeler ces fonctions.
"""

import re
from decimal import Decimal

from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.models import User

from .models import AuditLog, Contribution, Participation, Round, Tontine
from .money import format_money

# Ce qui compte pour un tour : confirmé ou en attente (ni rejeté, ni annulé).
LIVE_STATUSES = (Contribution.Status.PENDING, Contribution.Status.CONFIRMED)
# Tant que la tontine n'est ni suspendue ni archivée, un retard peut se régler.
SETTLING_STATUSES = (Tontine.Status.ACTIVE, Tontine.Status.COMPLETED)


# ---------------------------------------------------------------------------
# Droits
# ---------------------------------------------------------------------------

def is_platform_admin(user):
    return user.is_authenticated and (user.is_superuser or user.role == User.Role.ADMIN)


def is_platform_auditor(user):
    return user.is_authenticated and user.role == User.Role.AUDITOR


def get_participation(tontine, user):
    if not user.is_authenticated:
        return None
    return tontine.participations.filter(
        user=user, status=Participation.Status.ACTIVE
    ).first()


def is_organizer(tontine, user):
    return user.is_authenticated and tontine.created_by_id == user.id


def can_view(tontine, user):
    return (
        is_organizer(tontine, user)
        or get_participation(tontine, user) is not None
        or is_platform_admin(user)
        or is_platform_auditor(user)
    )


def can_manage(tontine, user):
    """Organisateur ou administrateur de la plateforme."""
    return is_organizer(tontine, user) or is_platform_admin(user)


def can_collect(tontine, user):
    """Peut saisir pour les autres et confirmer les cotisations."""
    if can_manage(tontine, user):
        return True
    participation = get_participation(tontine, user)
    return participation is not None and participation.role == Participation.Role.COLLECTOR


def other_collectors(user):
    """Les collecteurs, autres que cette personne, qui peuvent se connecter et confirmer."""
    return Participation.objects.filter(
        role=Participation.Role.COLLECTOR, status=Participation.Status.ACTIVE
    ).exclude(user=user).exclude(user__password__startswith=UNUSABLE_PASSWORD_PREFIX)


def can_review(contribution, user):
    """Confirmer ou rejeter ce versement. Jamais le sien, sauf l'organisateur quand
    aucun autre collecteur ne peut le faire : sinon le tour resterait bloqué."""
    tontine = contribution.round.tontine
    if not can_collect(tontine, user):
        return False
    return contribution.participation.user_id != user.id or can_review_own(tontine, user)


def can_review_own(tontine, user):
    return is_organizer(tontine, user) and not other_collectors(user).filter(tontine=tontine).exists()


def visible_tontines(user):
    qs = Tontine.objects.select_related("created_by")
    if is_platform_admin(user) or is_platform_auditor(user):
        return qs.all()
    return qs.filter(
        Q(created_by=user)
        | Q(
            participations__user=user,
            participations__status=Participation.Status.ACTIVE,
        )
    ).distinct()


def _require(condition, message="Action non autorisée."):
    if not condition:
        raise PermissionDenied(message)


def log(tontine, actor, action, message):
    return AuditLog.objects.create(
        tontine=tontine, actor=actor, action=action, message=message[:255]
    )


# ---------------------------------------------------------------------------
# Tontine
# ---------------------------------------------------------------------------

@transaction.atomic
def create_tontine(user, **fields):
    from billing.services import check_can_create_tontine

    check_can_create_tontine(user)
    tontine = Tontine.objects.create(created_by=user, **fields)
    # L'organisateur participe à sa tontine, en tant que collecteur.
    Participation.objects.create(
        tontine=tontine,
        user=user,
        role=Participation.Role.COLLECTOR,
        status=Participation.Status.ACTIVE,
    )
    log(tontine, user, AuditLog.Action.TONTINE_CREATED, f"Tontine « {tontine.name} » créée.")
    return tontine


@transaction.atomic
def update_tontine(tontine, user, changed_fields):
    _require(can_manage(tontine, user))
    if not tontine.is_draft:
        locked = {"contribution_amount", "frequency", "interval_days", "start_date", "currency"}
        if locked & set(changed_fields):
            raise ValidationError(
                "Le montant, la devise, la fréquence et la date de départ "
                "ne peuvent plus changer une fois la tontine lancée."
            )
    tontine.save()
    if changed_fields:
        log(
            tontine,
            user,
            AuditLog.Action.TONTINE_UPDATED,
            "Tontine modifiée : " + ", ".join(sorted(changed_fields)) + ".",
        )
    return tontine


def activation_problems(tontine):
    """Liste des conditions qui empêchent de lancer la tontine."""
    problems = []
    if not tontine.is_draft:
        problems.append("La tontine n'est plus en brouillon.")
    if not tontine.contribution_amount or tontine.contribution_amount <= 0:
        problems.append("Le montant de la cotisation doit être renseigné.")
    if not tontine.start_date:
        problems.append("La date du premier tour doit être renseignée.")
    if tontine.frequency == Tontine.Frequency.CUSTOM and not tontine.interval_days:
        problems.append("Une fréquence personnalisée demande un intervalle en jours.")
    if tontine.active_participations().count() < 2:
        problems.append("Il faut au moins 2 membres actifs.")
    return problems


@transaction.atomic
def activate_tontine(tontine, user):
    """Fige l'ordre de passage et génère tous les tours."""
    _require(can_manage(tontine, user))
    original = tontine
    tontine = Tontine.objects.select_for_update().get(pk=tontine.pk)
    problems = activation_problems(tontine)
    if problems:
        raise ValidationError(problems)

    members = list(tontine.active_participations().order_by("position", "joined_at", "id"))
    # Les membres sans position passent après ceux qui en ont une.
    members.sort(key=lambda p: (p.position is None, p.position or 0, p.joined_at, p.id))
    # Renumérotation 1..N, en deux temps pour respecter la contrainte d'unicité.
    Participation.objects.filter(pk__in=[p.pk for p in members]).update(position=None)
    for index, participation in enumerate(members, start=1):
        participation.position = index
        participation.save(update_fields=["position"])

    Round.objects.bulk_create(
        Round(
            tontine=tontine,
            number=index + 1,
            due_date=tontine.due_date_for(index),
            beneficiary=participation,
        )
        for index, participation in enumerate(members)
    )
    tontine.status = Tontine.Status.ACTIVE
    tontine.save(update_fields=["status", "updated_at"])
    # L'objet de l'appelant reflète aussi le nouvel état.
    original.status = tontine.status
    original.updated_at = tontine.updated_at
    log(
        tontine,
        user,
        AuditLog.Action.TONTINE_ACTIVATED,
        f"Tontine lancée avec {len(members)} membres et {len(members)} tours.",
    )
    return tontine


@transaction.atomic
def set_suspended(tontine, user, suspended):
    _require(can_manage(tontine, user))
    if suspended:
        if tontine.status != Tontine.Status.ACTIVE:
            raise ValidationError("Seule une tontine active peut être suspendue.")
        tontine.status = Tontine.Status.SUSPENDED
        action, message = AuditLog.Action.TONTINE_SUSPENDED, "Tontine suspendue."
    else:
        if tontine.status != Tontine.Status.SUSPENDED:
            raise ValidationError("Cette tontine n'est pas suspendue.")
        tontine.status = Tontine.Status.ACTIVE
        action, message = AuditLog.Action.TONTINE_RESUMED, "Tontine reprise."
    tontine.save(update_fields=["status", "updated_at"])
    log(tontine, user, action, message)
    return tontine


@transaction.atomic
def archive_tontine(tontine, user):
    """Range une tontine terminée, ou un brouillon créé par erreur."""
    _require(can_manage(tontine, user))
    tontine = Tontine.objects.select_for_update().get(pk=tontine.pk)
    if tontine.status not in (Tontine.Status.DRAFT, Tontine.Status.COMPLETED):
        raise ValidationError("Seule une tontine en brouillon ou terminée peut être archivée.")
    tontine.status = Tontine.Status.ARCHIVED
    tontine.save(update_fields=["status", "updated_at"])
    log(tontine, user, AuditLog.Action.TONTINE_ARCHIVED, "Tontine archivée.")
    return tontine


# ---------------------------------------------------------------------------
# Membres
# ---------------------------------------------------------------------------

@transaction.atomic
def add_member(tontine, actor, new_user):
    """Ajout par l'organisateur, ou adhésion par code (actor == new_user), avant ou
    après le lancement, tant que la formule de l'organisateur le permet."""
    if actor != new_user:
        _require(can_manage(tontine, actor))
    # Tours puis tontine, dans l'ordre des autres opérations : ni clôture ni autre
    # arrivée pendant l'ajout, et la limite de membres tient face à deux adhésions.
    list(tontine.rounds.select_for_update(of=("self",)).order_by("number"))
    tontine = Tontine.objects.select_for_update().get(pk=tontine.pk)
    if tontine.status == Tontine.Status.ARCHIVED:
        raise ValidationError("Cette tontine a été archivée par son organisateur.")
    if not tontine.accepts_members:
        raise ValidationError("On ne peut plus rejoindre cette tontine : elle est terminée.")
    participation = tontine.participations.filter(user=new_user).first()
    if participation and participation.status == Participation.Status.ACTIVE:
        raise ValidationError(f"{new_user.display_name} fait déjà partie de cette tontine.")
    from billing.services import check_can_add_member

    check_can_add_member(tontine)
    if participation and participation.last_round is not None:
        raise ValidationError(
            f"{new_user.display_name} a déjà été remplacé dans cette tontine et ne peut pas y revenir."
        )
    entry = late_entry(tontine)
    if participation:
        participation.status = Participation.Status.ACTIVE
        participation.role = Participation.Role.MEMBER
        participation.position = None
        participation.save(update_fields=["status", "role", "position"])
    else:
        participation = Participation.objects.create(
            tontine=tontine, user=new_user, status=Participation.Status.ACTIVE
        )
    if entry:
        _add_final_round(tontine, participation, entry)
        log(tontine, actor, AuditLog.Action.MEMBER_JOINED_LATE,
            f"{new_user.display_name} a rejoint la tontine en cours : cotise dès le tour {entry['start'].number}, "
            f"reçoit la cagnotte au tour {entry['number']}, ajouté à la fin.")
    else:
        log(tontine, actor, AuditLog.Action.MEMBER_JOINED, f"{new_user.display_name} a rejoint la tontine.")
    return participation


def late_entry(tontine):
    """
    Ce qui attend une personne qui rejoint une tontine lancée, ou None.

    Elle cotise à partir du prochain tour à échoir et reçoit la cagnotte d'un tour
    ajouté à la fin. Chacun verse à qui lui verse : elle ne doit rien pour les tours
    passés, et leurs bénéficiaires ne cotisent pas pour le sien. Tout le monde reçoit
    donc autant qu'il donne.
    """
    if tontine.is_draft or not tontine.accepts_members:
        return None
    rounds = list(tontine.rounds.order_by("number"))
    still_open = [r for r in rounds if r.is_open]
    if not still_open:
        return None
    today = timezone.localdate()
    # Pas de retard dès l'arrivée : un tour échu reste l'affaire des anciens.
    start = next((r for r in still_open if r.due_date >= today), still_open[-1])
    number = rounds[-1].number + 1
    payments = number - start.number + 1
    return {
        "start": start,
        "number": number,
        "due_date": tontine.due_date_for(number - 1),
        "payments": payments,
        "pot": payments * tontine.contribution_amount,
    }


def _add_final_round(tontine, newcomer, entry):
    start, number = entry["start"].number, entry["number"]
    newcomer.first_round = start
    newcomer.position = number
    newcomer.save(update_fields=["first_round", "position"])
    # Ceux dont la cagnotte se remplit sans le nouveau membre s'arrêtent avant la sienne.
    tontine.participations.filter(
        status=Participation.Status.ACTIVE, last_round__isnull=True, rounds_won__number__lt=start
    ).update(last_round=number - 1)
    Round.objects.create(
        tontine=tontine, number=number, due_date=entry["due_date"], beneficiary=newcomer
    )


@transaction.atomic
def add_guest(tontine, actor, name):
    """Ajoute une personne sans smartphone ni compte. Son compte n'a pas de mot
    de passe : personne ne peut s'y connecter, un collecteur saisit ses paiements."""
    _require(can_manage(tontine, actor))
    return add_member(tontine, actor, _create_guest(name))


def _create_guest(name):
    from accounts.names import available_username, has_phone_number

    name = " ".join(name.split())[:150]
    username = available_username(name)
    if not username:
        raise ValidationError("Indique le nom de la personne, avec au moins une lettre.")
    if has_phone_number(name):
        raise ValidationError("Tout le groupe verrait ce numéro. Écris plutôt le nom de la personne.")
    guest = User(username=username, first_name=name, role=User.Role.MEMBER)
    guest.set_unusable_password()
    guest.save()
    return guest


def find_by_code(code):
    """Tolère les minuscules, les espaces et les tirets dans le code."""
    cleaned = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return Tontine.objects.select_related("created_by").filter(invite_code=cleaned).first()


def join_by_code(user, code):
    tontine = find_by_code(code)
    if tontine is None:
        raise ValidationError("Code d'invitation inconnu.")
    add_member(tontine, user, user)
    return tontine


@transaction.atomic
def remove_member(tontine, actor, participation):
    """Retrait par l'organisateur, ou départ du membre lui-même, avant le lancement."""
    leaving = participation.user_id == actor.id
    _require(leaving or can_manage(tontine, actor))
    if participation.status != Participation.Status.ACTIVE:
        raise ValidationError("Cette personne ne fait plus partie de la tontine.")
    if not tontine.is_draft:
        raise ValidationError("La tontine est lancée : l'organisateur peut seulement remplacer un membre.")
    if participation.user_id == tontine.created_by_id:
        raise ValidationError("L'organisateur ne peut pas être retiré.")
    participation.status = Participation.Status.LEFT
    participation.position = None
    participation.save(update_fields=["status", "position"])
    log(
        tontine,
        actor,
        AuditLog.Action.MEMBER_REMOVED,
        f"{participation.user.display_name} a quitté la tontine."
        if leaving else f"{participation.user.display_name} a été retiré de la tontine.",
    )


def takeover_round(participation):
    """Premier tour que reprendrait un remplaçant, ou ValidationError si ce membre
    ne peut pas être remplacé."""
    tontine = participation.tontine
    who = participation.user.display_name
    if tontine.status not in (Tontine.Status.ACTIVE, Tontine.Status.SUSPENDED):
        raise ValidationError("On remplace un membre seulement quand la tontine est lancée.")
    if participation.status != Participation.Status.ACTIVE:
        raise ValidationError("Cette personne ne fait plus partie de la tontine.")
    if participation.user_id == tontine.created_by_id:
        raise ValidationError("L'organisateur ne peut pas être remplacé.")

    start = None
    for round_obj in participation.owed_rounds().filter(status=Round.Status.OPEN).order_by("number"):
        live = [c for c in round_obj.contributions.all()
                if c.participation_id == participation.pk and c.status in LIVE_STATUSES]
        paid = sum((c.amount for c in live if c.status == Contribution.Status.CONFIRMED), Decimal("0"))
        if start is None and paid < tontine.contribution_amount:
            start = round_obj.number
        if start is not None and live:
            raise ValidationError(
                f"{who} a déjà versé une partie du tour {round_obj.number}, ou payé ce tour d'avance. "
                "Complète les tours précédents ou annule ce versement, puis recommence."
            )
    if start is None:
        raise ValidationError(f"{who} a déjà payé tous les tours restants.")
    if not participation.rounds_won.filter(status=Round.Status.OPEN, number__gte=start).exists():
        raise ValidationError(
            f"{who} a déjà eu son tour de cagnotte et doit cotiser jusqu'au bout. "
            "Un collecteur peut toujours saisir ses paiements."
        )
    return start


@transaction.atomic
def replace_member(tontine, actor, participation, *, new_user=None, guest_name=""):
    """
    Remplace un membre après le lancement. Le remplaçant prend sa place dans
    l'ordre, donc sa cagnotte, et cotise à partir du premier tour non payé.
    Les versements passés restent au nom de l'ancien membre.
    """
    _require(can_manage(tontine, actor))
    # Verrou sur les tours : aucune cotisation ni clôture pendant l'échange.
    list(tontine.rounds.select_for_update(of=("self",)).order_by("number"))
    participation = Participation.objects.select_related("tontine", "user").get(
        pk=participation.pk, tontine=tontine
    )
    start = takeover_round(participation)
    if new_user is None:
        new_user = _create_guest(guest_name)
    existing = tontine.participations.filter(user=new_user).first()
    if existing and (existing.status == Participation.Status.ACTIVE or existing.last_round is not None):
        raise ValidationError(f"{new_user.display_name} fait ou a déjà fait partie de cette tontine.")

    position, last_round = participation.position, participation.last_round
    participation.status = Participation.Status.LEFT
    participation.last_round = start - 1
    participation.position = None
    participation.save(update_fields=["status", "last_round", "position"])
    newcomer = existing or Participation(tontine=tontine, user=new_user)
    newcomer.status = Participation.Status.ACTIVE
    newcomer.role = Participation.Role.MEMBER
    newcomer.first_round = start
    newcomer.last_round = last_round
    newcomer.position = position
    newcomer.save()
    participation.rounds_won.filter(status=Round.Status.OPEN).update(beneficiary=newcomer)

    log(tontine, actor, AuditLog.Action.MEMBER_REPLACED,
        f"{new_user.display_name} remplace {participation.user.display_name} à partir du tour {start}.")
    return newcomer


@transaction.atomic
def set_member_role(tontine, actor, participation, role):
    _require(can_manage(tontine, actor))
    if role not in Participation.Role.values:
        raise ValidationError("Rôle inconnu.")
    if participation.user_id == tontine.created_by_id:
        raise ValidationError("L'organisateur reste collecteur.")
    participation.role = role
    participation.save(update_fields=["role"])
    log(
        tontine,
        actor,
        AuditLog.Action.MEMBER_ROLE_CHANGED,
        f"{participation.user.display_name} est maintenant {participation.get_role_display().lower()}.",
    )


@transaction.atomic
def set_order(tontine, actor, ordered_participation_ids):
    """Fixe l'ordre de passage (liste d'identifiants de participations)."""
    _require(can_manage(tontine, actor))
    if not tontine.is_draft:
        raise ValidationError("L'ordre de passage est figé depuis le lancement.")
    members = {p.pk: p for p in tontine.active_participations()}
    if sorted(ordered_participation_ids) != sorted(members):
        raise ValidationError("L'ordre doit contenir chaque membre actif une seule fois.")
    Participation.objects.filter(pk__in=members).update(position=None)
    for index, pk in enumerate(ordered_participation_ids, start=1):
        members[pk].position = index
        members[pk].save(update_fields=["position"])
    log(tontine, actor, AuditLog.Action.ORDER_CHANGED, "Ordre de passage modifié.")


@transaction.atomic
def shuffle_order(tontine, actor):
    import secrets

    ids = list(tontine.active_participations().values_list("pk", flat=True))
    secrets.SystemRandom().shuffle(ids)
    set_order(tontine, actor, ids)


# ---------------------------------------------------------------------------
# Cotisations
# ---------------------------------------------------------------------------

def accepts_payments(round_obj):
    """Un tour clôturé reste payable en retard, même après la fin de la tontine."""
    status = round_obj.tontine.status
    if round_obj.is_open:
        return status == Tontine.Status.ACTIVE
    return status in SETTLING_STATUSES


def can_change(contribution, round_obj):
    """Les versements comptés à la clôture sont figés ; un retard payé ensuite se corrige encore."""
    if not accepts_payments(round_obj):
        return False
    if round_obj.is_open:
        return True
    return round_obj.closed_at is not None and contribution.recorded_at > round_obj.closed_at


@transaction.atomic
def record_contribution(round_obj, actor, participation, *, amount=None, method,
                        paid_on, reference=""):
    """
    Un membre déclare sa propre cotisation (en attente de confirmation), ou
    un collecteur l'enregistre pour un membre (confirmée directement).
    Plusieurs versements sont possibles, sans dépasser le montant dû.
    """
    # Verrou sur le tour : deux saisies simultanées ne dépassent pas le montant dû.
    round_obj = Round.objects.select_for_update(of=("self",)).select_related("tontine").get(pk=round_obj.pk)
    tontine = round_obj.tontine
    if not accepts_payments(round_obj):
        raise ValidationError("La tontine n'est pas active.")
    # Relu sous le verrou : le membre a pu être remplacé entre-temps.
    participation = round_obj.members().select_related("user").filter(pk=participation.pk).first()
    if participation is None:
        raise ValidationError("Ce membre ne participe pas à ce tour.")
    if not round_obj.is_open and round_obj.beneficiary_id == participation.pk:
        raise ValidationError("Ce tour est clôturé et sa cagnotte revenait à ce membre : il ne doit rien.")

    collector = can_collect(tontine, actor)
    _require(collector or participation.user_id == actor.id)

    live = list(round_obj.contributions.filter(participation=participation, status__in=LIVE_STATUSES))
    if any(c.status == Contribution.Status.PENDING for c in live):
        raise ValidationError(
            "Un versement de ce membre attend déjà une confirmation pour ce tour."
        )
    remaining = tontine.contribution_amount - sum((c.amount for c in live), Decimal("0"))
    if remaining <= 0:
        raise ValidationError("Ce membre a déjà tout payé pour ce tour.")

    amount = Decimal(amount) if amount not in (None, "") else remaining
    if amount <= 0:
        raise ValidationError({"amount": "Le montant doit être supérieur à zéro."})
    if amount > remaining:
        raise ValidationError({"amount":
            f"Il reste {format_money(remaining, tontine.currency)} à payer pour ce tour. "
            "Pour payer d'avance, saisis le surplus sur le tour suivant."
        })
    if paid_on > timezone.localdate():
        raise ValidationError({"paid_on": "La date du paiement ne peut pas être dans le futur."})

    contribution = Contribution(
        round=round_obj,
        participation=participation,
        amount=amount,
        method=method,
        paid_on=paid_on,
        reference=reference,
        recorded_by=actor,
    )
    # Son propre paiement reste toujours en attente, même pour l'organisateur.
    confirm_now = collector and participation.user_id != actor.id
    if confirm_now:
        contribution.status = Contribution.Status.CONFIRMED
        contribution.reviewed_by = actor
        contribution.reviewed_at = timezone.now()
    try:
        with transaction.atomic():
            contribution.save()
    except IntegrityError:
        raise ValidationError(
            "Un versement de ce membre attend déjà une confirmation pour ce tour."
        ) from None

    who = participation.user.display_name
    label = format_money(amount, tontine.currency)
    if amount < remaining:
        label += f", reste {format_money(remaining - amount, tontine.currency)}"
    if not round_obj.is_open:
        label += ", en retard"
    if confirm_now:
        message = f"Cotisation de {who} enregistrée et confirmée ({label}, tour {round_obj.number})."
    else:
        message = f"{who} a déclaré sa cotisation ({label}, tour {round_obj.number})."
    log(tontine, actor, AuditLog.Action.CONTRIBUTION_RECORDED, message)
    return contribution


@transaction.atomic
def review_contribution(contribution, actor, *, approve, reason=""):
    contribution = Contribution.objects.select_for_update().select_related(
        "round__tontine", "participation__user"
    ).get(pk=contribution.pk)
    tontine = contribution.round.tontine
    _require(can_collect(tontine, actor))
    if contribution.status != Contribution.Status.PENDING:
        raise ValidationError("Cette cotisation a déjà été traitée.")
    if not can_review(contribution, actor):
        raise ValidationError("On ne confirme pas son propre paiement : un autre collecteur doit le faire.")
    if not approve and not reason.strip():
        raise ValidationError("Indique le motif du rejet.")

    contribution.status = (
        Contribution.Status.CONFIRMED if approve else Contribution.Status.REJECTED
    )
    contribution.reviewed_by = actor
    contribution.reviewed_at = timezone.now()
    contribution.rejection_reason = "" if approve else reason.strip()[:255]
    contribution.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason"])

    who = contribution.participation.user.display_name
    number = contribution.round.number
    if approve:
        log(tontine, actor, AuditLog.Action.CONTRIBUTION_CONFIRMED,
            f"Cotisation de {who} confirmée ({format_money(contribution.amount, tontine.currency)}, tour {number}).")
    else:
        log(tontine, actor, AuditLog.Action.CONTRIBUTION_REJECTED,
            f"Cotisation de {who} rejetée (tour {number}) : {contribution.rejection_reason}")
    return contribution


@transaction.atomic
def confirm_contributions(actor, ids):
    """Confirme d'un coup les versements choisis. Ceux déjà traités entre-temps, ou
    qu'on n'a pas le droit de confirmer soi-même, sont laissés de côté. Renvoie le nombre confirmé."""
    done = 0
    pending = Contribution.objects.filter(pk__in=ids, status=Contribution.Status.PENDING)
    for contribution in pending.order_by("pk"):
        try:
            review_contribution(contribution, actor, approve=True)
        except ValidationError:
            continue
        done += 1
    return done


@transaction.atomic
def cancel_contribution(contribution, actor, reason=""):
    """
    Corrige une erreur de saisie tant que le tour est ouvert, ou sur un retard
    payé après la clôture :
    - le membre annule sa propre déclaration encore en attente ;
    - l'organisateur annule une cotisation confirmée, avec un motif.
    La ligne est conservée et l'annulation inscrite au journal.
    """
    round_obj = Round.objects.select_for_update(of=("self",)).select_related("tontine").get(
        pk=contribution.round_id
    )
    contribution = Contribution.objects.select_for_update(of=("self",)).select_related(
        "participation__user"
    ).get(pk=contribution.pk)
    tontine = round_obj.tontine
    mine = contribution.participation.user_id == actor.id
    reason = reason.strip()[:255]

    if contribution.status == Contribution.Status.PENDING:
        _require(mine)
    else:
        _require(can_manage(tontine, actor))
        if contribution.status != Contribution.Status.CONFIRMED:
            raise ValidationError("Cette cotisation est déjà rejetée ou annulée.")
        if not reason:
            raise ValidationError("Indique le motif de la correction.")
    if not accepts_payments(round_obj):
        raise ValidationError("La tontine n'est pas active.")
    if not can_change(contribution, round_obj):
        raise ValidationError("Ce versement a été compté à la clôture du tour : il ne change plus.")

    contribution.status = Contribution.Status.CANCELLED
    contribution.reviewed_by = actor
    contribution.reviewed_at = timezone.now()
    contribution.rejection_reason = reason
    contribution.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason"])

    message = (
        f"Cotisation de {contribution.participation.user.display_name} annulée "
        f"({format_money(contribution.amount, tontine.currency)}, tour {round_obj.number})"
    )
    log(tontine, actor, AuditLog.Action.CONTRIBUTION_CANCELLED,
        f"{message} : {reason}" if reason else f"{message}.")
    return contribution


@transaction.atomic
def close_round(round_obj, actor):
    """Clôture un tour : la cagnotte a été remise au bénéficiaire."""
    round_obj = Round.objects.select_for_update().select_related("tontine").get(pk=round_obj.pk)
    tontine = round_obj.tontine
    _require(can_collect(tontine, actor))
    if tontine.status != Tontine.Status.ACTIVE:
        raise ValidationError("La tontine n'est pas active.")
    if not round_obj.is_open:
        raise ValidationError("Ce tour est déjà clôturé.")
    earlier = tontine.rounds.filter(status=Round.Status.OPEN, number__lt=round_obj.number).first()
    if earlier:
        raise ValidationError(f"Clôture d'abord le tour {earlier.number}.")
    if round_obj.contributions.filter(status=Contribution.Status.PENDING).exists():
        raise ValidationError("Des cotisations attendent encore une confirmation.")

    status = round_status(round_obj)
    round_obj.status = Round.Status.CLOSED
    round_obj.closed_at = timezone.now()
    round_obj.closed_by = actor
    round_obj.save(update_fields=["status", "closed_at", "closed_by"])

    message = (
        f"Tour {round_obj.number} clôturé : {format_money(status['collected'], tontine.currency)} remis à "
        f"{round_obj.beneficiary.user.display_name}."
    )
    if status["unpaid"]:
        names = ", ".join(p.user.display_name for p in status["unpaid"])
        message += f" Impayés : {names}."
    if status["partial"]:
        names = ", ".join(
            f"{row['participation'].user.display_name} (reste {format_money(row['remaining'], tontine.currency)})"
            for row in status["partial"]
        )
        message += f" Incomplets : {names}."
    log(tontine, actor, AuditLog.Action.ROUND_CLOSED, message)

    if not tontine.rounds.filter(status=Round.Status.OPEN).exists():
        tontine.status = Tontine.Status.COMPLETED
        tontine.save(update_fields=["status", "updated_at"])
        log(tontine, actor, AuditLog.Action.TONTINE_COMPLETED, "Tous les tours sont clôturés : tontine terminée.")
    return round_obj


@transaction.atomic
def confirm_receipt(round_obj, actor):
    """Le bénéficiaire confirme avoir reçu la cagnotte d'un tour clôturé."""
    round_obj = Round.objects.select_for_update(of=("self",)).select_related(
        "tontine", "beneficiary__user"
    ).get(pk=round_obj.pk)
    _require(round_obj.beneficiary.user_id == actor.id)
    if round_obj.is_open:
        raise ValidationError("Ce tour n'est pas encore clôturé.")
    if round_obj.received_at:
        raise ValidationError("Tu as déjà confirmé la réception de cette cagnotte.")
    round_obj.received_at = timezone.now()
    round_obj.save(update_fields=["received_at"])
    log(round_obj.tontine, actor, AuditLog.Action.POT_RECEIVED,
        f"{actor.display_name} confirme avoir reçu la cagnotte du tour {round_obj.number}.")
    return round_obj


# ---------------------------------------------------------------------------
# Lecture : états et tableau de bord
# ---------------------------------------------------------------------------

def round_status(round_obj):
    """Situation d'un tour : qui a tout payé, une partie, qui attend, qui manque."""
    due = round_obj.tontine.contribution_amount or Decimal("0")
    members = list(round_obj.members().select_related("user"))
    live = {}
    for c in round_obj.contributions.filter(status__in=LIVE_STATUSES).select_related(
        "recorded_by", "reviewed_by"
    ).order_by("recorded_at", "id"):
        live.setdefault(c.participation_id, []).append(c)

    rows = []
    for participation in members:
        contributions = live.get(participation.pk, [])
        paid = sum(
            (c.amount for c in contributions if c.status == Contribution.Status.CONFIRMED), Decimal("0")
        )
        pending = any(c.status == Contribution.Status.PENDING for c in contributions)
        if paid >= due and paid > 0:
            state = "paid"
        elif pending:
            state = "pending"
        else:
            state = "partial" if paid else "unpaid"
        rows.append({
            "participation": participation,
            "contributions": contributions,
            "paid": paid,
            "remaining": max(due - paid, Decimal("0")),
            "state": state,
        })

    def in_state(state):
        return [row["participation"] for row in rows if row["state"] == state]

    collected = sum((row["paid"] for row in rows), Decimal("0"))
    # Ce qui a été remis à la clôture, sans les retards payés depuis.
    handed = collected if round_obj.closed_at is None else sum((
        c.amount for contributions in live.values() for c in contributions
        if c.status == Contribution.Status.CONFIRMED and c.recorded_at <= round_obj.closed_at
    ), Decimal("0"))
    return {
        "members": members,
        "rows": rows,
        "due": due,
        "confirmed": in_state("paid"),
        "pending": in_state("pending"),
        "unpaid": in_state("unpaid"),
        "partial": [row for row in rows if row["state"] == "partial"],
        "collected": collected,
        "handed": handed,
        "expected": due * len(members),
        "missing": sum((row["remaining"] for row in rows), Decimal("0")),
        "is_late": round_obj.is_open and round_obj.due_date < timezone.localdate(),
    }


def current_round(tontine):
    return tontine.rounds.filter(status=Round.Status.OPEN).order_by("number").first()


def closed_round_debts(tontine):
    """Ce qui reste dû sur les tours clôturés, du plus ancien au plus récent.

    Le bénéficiaire du tour n'y figure pas : sa part manquante lui revenait.
    """
    if tontine.status not in SETTLING_STATUSES or not tontine.contribution_amount:
        return []
    rounds = list(
        tontine.rounds.filter(status=Round.Status.CLOSED)
        .select_related("beneficiary__user").order_by("number")
    )
    paid, waiting = {}, set()
    for c in Contribution.objects.filter(round__in=rounds, status__in=LIVE_STATUSES):
        key = (c.round_id, c.participation_id)
        if c.status == Contribution.Status.PENDING:
            waiting.add(key)
        else:
            paid[key] = paid.get(key, Decimal("0")) + c.amount
    participations = list(tontine.participations.select_related("user"))
    debts = []
    for round_obj in rounds:
        round_obj.tontine = tontine
        for p in participations:
            key = (round_obj.pk, p.pk)
            remaining = tontine.contribution_amount - paid.get(key, Decimal("0"))
            if p.owes(round_obj.number) and p.pk != round_obj.beneficiary_id and remaining > 0:
                debts.append({
                    "round": round_obj, "participation": p, "remaining": remaining, "pending": key in waiting,
                })
    return debts


def my_closed_debts(user):
    """Mes retards sur des tours clôturés, toutes tontines confondues."""
    tontines = Tontine.objects.filter(
        status__in=SETTLING_STATUSES, rounds__status=Round.Status.CLOSED,
        participations__user=user, participations__status=Participation.Status.ACTIVE,
    ).distinct()
    debts = [d for t in tontines for d in closed_round_debts(t) if d["participation"].user_id == user.pk]
    return sorted(debts, key=lambda d: d["round"].due_date)


def dashboard_data(user):
    today = timezone.localdate()
    # Sous-requête : le filtre « mes tontines » ne doit pas restreindre le comptage.
    members_count = (
        Participation.objects.filter(
            tontine=OuterRef("pk"), status=Participation.Status.ACTIVE
        )
        .order_by()
        .values("tontine")
        .annotate(n=Count("pk"))
        .values("n")
    )
    tontines = list(
        visible_tontines(user).exclude(status=Tontine.Status.ARCHIVED).annotate(
            members_count=Coalesce(Subquery(members_count), 0)
        )
    )
    my_participations = Participation.objects.filter(
        user=user, status=Participation.Status.ACTIVE
    )

    # Tours ouverts et échus que je n'ai pas fini de payer (hors versement en attente).
    my_late, my_today = [], []
    for participation in my_participations.select_related("tontine"):
        if participation.tontine.status != Tontine.Status.ACTIVE:
            continue
        rounds = participation.owed_rounds().filter(
            status=Round.Status.OPEN, due_date__lte=today
        ).exclude(
            contributions__in=Contribution.objects.filter(
                participation=participation, status=Contribution.Status.PENDING
            )
        ).annotate(
            my_paid=Coalesce(
                Sum("contributions__amount", filter=Q(
                    contributions__participation=participation,
                    contributions__status=Contribution.Status.CONFIRMED,
                )),
                Decimal("0"),
            )
        ).filter(my_paid__lt=participation.tontine.contribution_amount)
        for round_obj in rounds.select_related("tontine", "beneficiary__user"):
            round_obj.my_remaining = participation.tontine.contribution_amount - round_obj.my_paid
            (my_late if round_obj.due_date < today else my_today).append(round_obj)

    # Mes versements rejetés que je n'ai pas encore refaits (le plus récent par tour).
    my_rejected = {}
    for c in Contribution.objects.filter(
        participation__in=my_participations,
        status=Contribution.Status.REJECTED,
    ).filter(
        Q(round__status=Round.Status.OPEN, round__tontine__status=Tontine.Status.ACTIVE)
        | Q(round__closed_at__lt=F("recorded_at"), round__tontine__status__in=SETTLING_STATUSES)
    ).select_related("round__tontine").order_by("-recorded_at"):
        redone = Contribution.objects.filter(
            round=c.round, participation=c.participation,
            status__in=LIVE_STATUSES, recorded_at__gt=c.recorded_at,
        ).exists()
        if not redone:
            my_rejected.setdefault(c.round_id, c)

    # Cagnottes remises, d'après le collecteur, dont je n'ai pas confirmé la réception.
    to_acknowledge = (
        Round.objects.filter(
            beneficiary__user=user, status=Round.Status.CLOSED, received_at__isnull=True
        ).select_related("tontine").order_by("-closed_at")
    )

    collect_tontine_ids = [t.id for t in tontines if can_collect(t, user)]
    with_other_collector = other_collectors(user).filter(tontine__in=collect_tontine_ids).values("tontine")
    # Mon propre paiement n'y figure que si personne d'autre ne peut le confirmer.
    organized_alone = [
        pk for pk in Tontine.objects.filter(pk__in=collect_tontine_ids, created_by=user)
        .exclude(pk__in=with_other_collector).values_list("pk", flat=True)
    ]
    to_review = (
        Contribution.objects.filter(
            status=Contribution.Status.PENDING,
            round__tontine_id__in=collect_tontine_ids,
        )
        .filter(~Q(participation__user=user) | Q(round__tontine__in=organized_alone))
        .select_related("round__tontine", "participation__user")
        .order_by("recorded_at")
    )

    total_paid = Contribution.objects.filter(
        participation__in=my_participations, status=Contribution.Status.CONFIRMED
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

    upcoming = (
        Round.objects.filter(
            tontine__in=[t for t in tontines if t.status == Tontine.Status.ACTIVE],
            status=Round.Status.OPEN,
            due_date__gte=today,
        )
        .select_related("tontine", "beneficiary__user")
        .order_by("due_date")[:5]
    )

    return {
        "tontines": tontines,
        "my_late": sorted(my_late, key=lambda r: r.due_date),
        "my_today": my_today,
        "my_debts": my_closed_debts(user),
        "my_rejected": list(my_rejected.values()),
        "to_acknowledge": list(to_acknowledge),
        "to_review": list(to_review[:20]),
        "to_review_count": to_review.count(),
        "total_paid": total_paid,
        "upcoming": list(upcoming),
        "active_count": sum(1 for t in tontines if t.status == Tontine.Status.ACTIVE),
    }
