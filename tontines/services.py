"""
Logique métier de CotiTrack.

Toutes les opérations qui modifient l'état d'une tontine passent par ce
module : il vérifie les règles, écrit dans une transaction et ajoute une
entrée au journal d'audit. Les vues ne font qu'appeler ces fonctions.
"""

from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.models import User

from .models import AuditLog, Contribution, Participation, Round, Tontine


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


# ---------------------------------------------------------------------------
# Membres
# ---------------------------------------------------------------------------

@transaction.atomic
def add_member(tontine, actor, new_user):
    """Ajout par l'organisateur, ou adhésion par code (actor == new_user)."""
    if actor != new_user:
        _require(can_manage(tontine, actor))
    if not tontine.is_draft:
        raise ValidationError(
            "On ne peut plus rejoindre cette tontine : elle a déjà été lancée."
        )
    participation = tontine.participations.filter(user=new_user).first()
    if participation and participation.status == Participation.Status.ACTIVE:
        raise ValidationError(f"{new_user.username} fait déjà partie de cette tontine.")
    from billing.services import check_can_add_member

    check_can_add_member(tontine)
    if participation:
        participation.status = Participation.Status.ACTIVE
        participation.role = Participation.Role.MEMBER
        participation.position = None
        participation.save(update_fields=["status", "role", "position"])
    else:
        participation = Participation.objects.create(
            tontine=tontine, user=new_user, status=Participation.Status.ACTIVE
        )
    log(tontine, actor, AuditLog.Action.MEMBER_JOINED, f"{new_user.username} a rejoint la tontine.")
    return participation


def join_by_code(user, code):
    tontine = Tontine.objects.filter(invite_code=code.strip().upper()).first()
    if tontine is None:
        raise ValidationError("Code d'invitation inconnu.")
    add_member(tontine, user, user)
    return tontine


@transaction.atomic
def remove_member(tontine, actor, participation):
    _require(can_manage(tontine, actor))
    if not tontine.is_draft:
        raise ValidationError("On ne retire plus de membre après le lancement.")
    if participation.user_id == tontine.created_by_id:
        raise ValidationError("L'organisateur ne peut pas être retiré.")
    participation.status = Participation.Status.LEFT
    participation.position = None
    participation.save(update_fields=["status", "position"])
    log(
        tontine,
        actor,
        AuditLog.Action.MEMBER_REMOVED,
        f"{participation.user.username} a été retiré de la tontine.",
    )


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
        f"{participation.user.username} est maintenant {participation.get_role_display().lower()}.",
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

@transaction.atomic
def record_contribution(round_obj, actor, participation, *, amount=None, method,
                        paid_on, reference=""):
    """
    Un membre déclare sa propre cotisation (en attente de confirmation), ou
    un collecteur l'enregistre pour un membre (confirmée directement).
    """
    tontine = round_obj.tontine
    if tontine.status != Tontine.Status.ACTIVE:
        raise ValidationError("La tontine n'est pas active.")
    if not round_obj.is_open:
        raise ValidationError("Ce tour est clôturé.")
    if participation.tontine_id != tontine.id or participation.status != Participation.Status.ACTIVE:
        raise ValidationError("Ce membre ne fait pas partie de la tontine.")

    collector = can_collect(tontine, actor)
    _require(collector or participation.user_id == actor.id)

    amount = Decimal(amount) if amount not in (None, "") else tontine.contribution_amount
    if amount is None or amount <= 0:
        raise ValidationError("Le montant doit être supérieur à zéro.")
    if paid_on > timezone.localdate():
        raise ValidationError("La date du paiement ne peut pas être dans le futur.")

    contribution = Contribution(
        round=round_obj,
        participation=participation,
        amount=amount,
        method=method,
        paid_on=paid_on,
        reference=reference,
        recorded_by=actor,
    )
    # Un collecteur ne valide pas sa propre cotisation (sauf l'organisateur).
    confirm_now = collector and (
        participation.user_id != actor.id or can_manage(tontine, actor)
    )
    if confirm_now:
        contribution.status = Contribution.Status.CONFIRMED
        contribution.reviewed_by = actor
        contribution.reviewed_at = timezone.now()
    try:
        with transaction.atomic():
            contribution.save()
    except IntegrityError:
        raise ValidationError(
            "Une cotisation est déjà enregistrée pour ce membre sur ce tour."
        ) from None

    who = participation.user.username
    if confirm_now:
        message = f"Cotisation de {who} enregistrée et confirmée ({amount} {tontine.currency}, tour {round_obj.number})."
    else:
        message = f"{who} a déclaré sa cotisation ({amount} {tontine.currency}, tour {round_obj.number})."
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
    if contribution.participation.user_id == actor.id and not can_manage(tontine, actor):
        raise ValidationError("Un collecteur ne confirme pas sa propre cotisation.")
    if not approve and not reason.strip():
        raise ValidationError("Indique le motif du rejet.")

    contribution.status = (
        Contribution.Status.CONFIRMED if approve else Contribution.Status.REJECTED
    )
    contribution.reviewed_by = actor
    contribution.reviewed_at = timezone.now()
    contribution.rejection_reason = "" if approve else reason.strip()[:255]
    contribution.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason"])

    who = contribution.participation.user.username
    number = contribution.round.number
    if approve:
        log(tontine, actor, AuditLog.Action.CONTRIBUTION_CONFIRMED,
            f"Cotisation de {who} confirmée (tour {number}).")
    else:
        log(tontine, actor, AuditLog.Action.CONTRIBUTION_REJECTED,
            f"Cotisation de {who} rejetée (tour {number}) : {contribution.rejection_reason}")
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
    if round_obj.contributions.filter(status=Contribution.Status.PENDING).exists():
        raise ValidationError("Des cotisations attendent encore une confirmation.")

    status = round_status(round_obj)
    round_obj.status = Round.Status.CLOSED
    round_obj.closed_at = timezone.now()
    round_obj.closed_by = actor
    round_obj.save(update_fields=["status", "closed_at", "closed_by"])

    message = (
        f"Tour {round_obj.number} clôturé : {status['collected']} {tontine.currency} remis à "
        f"{round_obj.beneficiary.user.username}."
    )
    if status["unpaid"]:
        names = ", ".join(p.user.username for p in status["unpaid"])
        message += f" Impayés : {names}."
    log(tontine, actor, AuditLog.Action.ROUND_CLOSED, message)

    if not tontine.rounds.filter(status=Round.Status.OPEN).exists():
        tontine.status = Tontine.Status.COMPLETED
        tontine.save(update_fields=["status", "updated_at"])
        log(tontine, actor, AuditLog.Action.TONTINE_COMPLETED, "Tous les tours sont clôturés : tontine terminée.")
    return round_obj


# ---------------------------------------------------------------------------
# Lecture : états et tableau de bord
# ---------------------------------------------------------------------------

def round_status(round_obj):
    """Situation d'un tour : qui a payé, qui est en attente, qui manque."""
    members = list(
        round_obj.tontine.active_participations().select_related("user")
    )
    live = {
        c.participation_id: c
        for c in round_obj.contributions.exclude(status=Contribution.Status.REJECTED)
    }
    confirmed = [p for p in members if p.pk in live and live[p.pk].status == Contribution.Status.CONFIRMED]
    pending = [p for p in members if p.pk in live and live[p.pk].status == Contribution.Status.PENDING]
    unpaid = [p for p in members if p.pk not in live]
    collected = sum(
        (live[p.pk].amount for p in confirmed), Decimal("0")
    )
    expected = (round_obj.tontine.contribution_amount or Decimal("0")) * len(members)
    return {
        "members": members,
        "contributions": live,
        "confirmed": confirmed,
        "pending": pending,
        "unpaid": unpaid,
        "collected": collected,
        "expected": expected,
        "is_late": round_obj.is_open and round_obj.due_date < timezone.localdate(),
    }


def current_round(tontine):
    return tontine.rounds.filter(status=Round.Status.OPEN).order_by("number").first()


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
        visible_tontines(user).annotate(
            members_count=Coalesce(Subquery(members_count), 0)
        )
    )
    my_participations = Participation.objects.filter(
        user=user, status=Participation.Status.ACTIVE
    )

    # Tours ouverts et échus pour lesquels je n'ai aucune cotisation valide.
    my_late = []
    for participation in my_participations.select_related("tontine"):
        if participation.tontine.status != Tontine.Status.ACTIVE:
            continue
        rounds = participation.tontine.rounds.filter(
            status=Round.Status.OPEN, due_date__lte=today
        ).exclude(
            contributions__participation=participation,
            contributions__status__in=[
                Contribution.Status.PENDING,
                Contribution.Status.CONFIRMED,
            ],
        )
        my_late.extend(rounds.select_related("tontine", "beneficiary__user"))

    collect_tontine_ids = [t.id for t in tontines if can_collect(t, user)]
    to_review = (
        Contribution.objects.filter(
            status=Contribution.Status.PENDING,
            round__tontine_id__in=collect_tontine_ids,
        )
        .exclude(participation__user=user)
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

    # Ma prochaine cotisation : premier tour ouvert à venir que je n'ai pas encore payé.
    my_next = None
    for participation in my_participations.select_related("tontine"):
        if participation.tontine.status != Tontine.Status.ACTIVE:
            continue
        nxt = (
            participation.tontine.rounds.filter(status=Round.Status.OPEN, due_date__gte=today)
            .exclude(
                contributions__participation=participation,
                contributions__status__in=[Contribution.Status.PENDING, Contribution.Status.CONFIRMED],
            )
            .select_related("tontine", "beneficiary__user")
            .order_by("due_date")
            .first()
        )
        if nxt and (my_next is None or nxt.due_date < my_next.due_date):
            my_next = nxt
    if my_next:
        my_next.days_left = (my_next.due_date - today).days

    return {
        "tontines": tontines,
        "my_next": my_next,
        "my_late": sorted(my_late, key=lambda r: r.due_date),
        "to_review": list(to_review[:20]),
        "to_review_count": to_review.count(),
        "total_paid": total_paid,
        "upcoming": list(upcoming),
        "active_count": sum(1 for t in tontines if t.status == Tontine.Status.ACTIVE),
    }
