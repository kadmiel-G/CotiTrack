from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts import faces, recovery
from billing.services import check_can_create_tontine, places_left

from . import notifications, reminders, services
from .forms import AddGuestForm, AddMemberForm, ContributionForm, GoalForm, JoinForm, RejectForm, ReplaceMemberForm, TontineForm
from .business import business_data
from .home import home_data, tontine_cards
from .models import Contribution, Participation, Round, Tontine
from .money import format_money


def safe_next(request):
    """Redirection vers ?next= uniquement si l'URL reste sur ce site."""
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(target)
    return None


def _errors(exc):
    return exc.messages if hasattr(exc, "messages") else [str(exc)]


def handle_validation(view):
    """Transforme une règle métier non respectée en message, puis redirige."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except ValidationError as exc:
            for message in _errors(exc):
                messages.error(request, message)
            referer = request.META.get("HTTP_REFERER")
            if referer and url_has_allowed_host_and_scheme(
                referer, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            ):
                return safe_next(request) or redirect(referer)
            return safe_next(request) or redirect("dashboard")

    return wrapper


def get_visible_tontine(user, pk):
    tontine = get_object_or_404(Tontine.objects.select_related("created_by"), pk=pk)
    if not services.can_view(tontine, user):
        # 404 plutôt que 403 : on ne révèle pas l'existence de la tontine.
        raise Http404
    return tontine


def get_visible_round(user, pk):
    round_obj = get_object_or_404(
        Round.objects.select_related("tontine", "beneficiary__user"), pk=pk
    )
    if not services.can_view(round_obj.tontine, user):
        raise Http404
    return round_obj


# ---------------------------------------------------------------------------
# Tableau de bord et liste
# ---------------------------------------------------------------------------

@login_required
def dashboard(request):
    return render(request, "tontines/dashboard.html", {
        **home_data(request.user),
        "suggest_recovery_code": recovery.should_suggest(request.user),
    })


@login_required
def business(request):
    """Vue d'ensemble des groupes « Au travail » que je gère ou collecte."""
    return render(request, "tontines/business.html", business_data(request.user))


@login_required
def notification_list(request):
    user = request.user
    items = notifications.for_user(user)
    user.notifications_seen_at = timezone.now()
    user.save(update_fields=["notifications_seen_at"])
    return render(request, "tontines/notifications.html", {
        "groups": [g for g in (
            ("Nouveau", [i for i in items if i["new"]]), ("Déjà vu", [i for i in items if not i["new"]]),
        ) if g[1]],
        "all_off": not (user.notify_reminders or user.notify_payments or user.notify_activity),
    })


@login_required
def tontine_list(request):
    cards = tontine_cards(services.visible_tontines(request.user))
    preparing = [c for c in cards if c["tontine"].status == Tontine.Status.DRAFT]
    running = [c for c in cards if c["tontine"].status in (Tontine.Status.ACTIVE, Tontine.Status.SUSPENDED)]
    over = [c for c in cards if c not in preparing and c not in running]
    return render(request, "tontines/tontine_list.html", {
        "groups": [g for g in (("En cours", running), ("En préparation", preparing), ("Terminées", over)) if g[1]],
    })


# ---------------------------------------------------------------------------
# Tontine
# ---------------------------------------------------------------------------

# Ce que l'on dit après « On cotise chaque ».
FREQUENCY_CHOICES = [
    (Tontine.Frequency.DAILY, "Jour"), (Tontine.Frequency.WEEKLY, "Semaine"),
    (Tontine.Frequency.MONTHLY, "Mois"), (Tontine.Frequency.CUSTOM, "Autre"),
]


@login_required
def tontine_create(request):
    form = TontineForm(request.POST or None, initial={"group_type": request.GET.get("groupe", "")})
    if request.method == "POST" and form.is_valid():
        try:
            tontine = services.create_tontine(request.user, **form.cleaned_data)
        except ValidationError as exc:
            for message in _errors(exc):
                form.add_error(None, message)
            return render(request, "tontines/tontine_create.html", {
                "form": form, "frequencies": FREQUENCY_CHOICES, "limit_reached": True,
            })
        messages.success(
            request,
            f"Tontine créée. Partage le code {tontine.invite_code} pour inviter les membres.",
            extra_tags="fx-create",
        )
        return redirect("tontine_detail", pk=tontine.pk)
    limit_message = ""
    if request.method == "GET":
        # Dire la limite avant les trois étapes, pas après.
        try:
            check_can_create_tontine(request.user)
        except ValidationError as exc:
            limit_message = " ".join(_errors(exc))
    return render(request, "tontines/tontine_create.html", {
        "form": form, "frequencies": FREQUENCY_CHOICES, "limit_message": limit_message,
    })


@login_required
@handle_validation
def tontine_edit(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    if not services.can_manage(tontine, request.user):
        raise PermissionDenied
    form = TontineForm(request.POST or None, instance=tontine)
    if request.method == "POST" and form.is_valid():
        changed = set(form.changed_data)
        form.save(commit=False)
        services.update_tontine(tontine, request.user, changed)
        messages.success(request, "Tontine mise à jour.")
        return redirect("tontine_detail", pk=tontine.pk)
    return render(request, "tontines/tontine_form.html", {"form": form, "tontine": tontine})


@login_required
def tontine_detail(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    user = request.user
    participations = tontine.participations.filter(
        status=Participation.Status.ACTIVE
    ).select_related("user")
    rounds = list(tontine.rounds.select_related("beneficiary__user").order_by("number"))
    current = services.current_round(tontine)
    status = services.round_status(current) if current else None
    mine = services.get_participation(tontine, user)
    can_collect = services.can_collect(tontine, user)
    reminder = reminders.for_round(
        current, status, user, request.build_absolute_uri(reverse("round_detail", args=[current.pk]))
    ) if current and can_collect and tontine.status == Tontine.Status.ACTIVE else None
    context = {
        "tontine": tontine,
        "participations": participations,
        "rounds": rounds,
        "current_round": current,
        "current_status": status,
        "my_state": next(
            (r["state"] for r in status["rows"] if mine and r["participation"].pk == mine.pk), None
        ) if status else None,
        "can_manage": services.can_manage(tontine, user),
        "can_collect": can_collect,
        "reminder": reminder,
        "to_confirm": sum(
            services.can_review_own(tontine, user) if p.user_id == user.pk else can_collect
            for p in status["pending"]
        ) if status else 0,
        "my_participation": mine,
        "debts": [
            d for d in services.closed_round_debts(tontine) if can_collect or d["participation"].user_id == user.pk
        ],
        "goal_form": GoalForm(instance=mine) if mine and mine.can_set_goal else None,
        "activation_problems": services.activation_problems(tontine) if tontine.is_draft else [],
        "add_member_form": AddMemberForm(),
        "add_guest_form": AddGuestForm(),
        "can_archive": tontine.status in (Tontine.Status.DRAFT, Tontine.Status.COMPLETED),
        "places_left": places_left(tontine) if tontine.accepts_members else 0,
        "invite_url": request.build_absolute_uri(f"{reverse('tontine_join')}?code={tontine.invite_code}"),
        "roles": Participation.Role.choices,
        "recent_logs": tontine.audit_logs.select_related("actor")[:8],
    }
    return render(request, "tontines/tontine_detail.html", context)


@handle_validation
def tontine_join(request):
    """Rejoindre avec un code. Le lien d'invitation montre le groupe avant l'inscription."""
    invited = services.find_by_code(request.GET.get("code"))
    if not request.user.is_authenticated:
        if request.method == "GET" and invited and invited.status != Tontine.Status.ARCHIVED:
            return render(request, "tontines/invitation.html", {
                "tontine": invited, "members_count": invited.active_participations().count(),
                "places_left": places_left(invited), "entry": services.late_entry(invited),
            })
        return redirect_to_login(request.get_full_path())
    if request.method == "GET" and invited and services.get_participation(invited, request.user):
        return redirect("tontine_detail", pk=invited.pk)
    form = JoinForm(request.POST or request.GET or None)
    if request.method == "POST" and form.is_valid():
        tontine = services.join_by_code(request.user, form.cleaned_data["code"])
        messages.success(request, f"Bienvenue dans « {tontine.name} » !", extra_tags="fx-join")
        return redirect("tontine_detail", pk=tontine.pk)
    return render(request, "tontines/join.html", {
        "form": form, "invited": invited, "entry": services.late_entry(invited) if invited else None,
    })


@login_required
@require_POST
@handle_validation
def goal_update(request, pk):
    """Le membre note ce qu'il veut faire de sa cagnotte."""
    mine = services.get_participation(get_visible_tontine(request.user, pk), request.user)
    if mine is None:
        raise PermissionDenied
    form = GoalForm(request.POST, instance=mine)
    if not form.is_valid():
        raise ValidationError(form.errors["goal"])
    form.save()
    messages.success(request, "Ton projet est enregistré." if mine.goal else "Ton projet est effacé.")
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def tontine_activate(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    services.activate_tontine(tontine, request.user)
    messages.success(request, "La tontine est lancée : les tours ont été générés.", extra_tags="fx-launch")
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def tontine_suspend(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    suspend = request.POST.get("action") != "resume"
    services.set_suspended(tontine, request.user, suspend)
    messages.success(request, "Tontine suspendue." if suspend else "Tontine reprise.")
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def tontine_archive(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    services.archive_tontine(tontine, request.user)
    messages.success(request, f"« {tontine.name} » est archivée.")
    return redirect("tontine_list")


@login_required
def tontine_audit(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    logs = tontine.audit_logs.select_related("actor")
    return render(request, "tontines/audit.html", {"tontine": tontine, "logs": logs})


# ---------------------------------------------------------------------------
# Membres
# ---------------------------------------------------------------------------

def _get_participation(tontine, participation_pk):
    return get_object_or_404(
        Participation.objects.select_related("user"), pk=participation_pk, tontine=tontine
    )


@login_required
@require_POST
@handle_validation
def member_add(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    form = AddMemberForm(request.POST)
    if not form.is_valid():
        raise ValidationError(form.errors["username"])
    services.add_member(tontine, request.user, form.user)
    messages.success(request, f"{form.user.display_name} a été ajouté.")
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def guest_add(request, pk):
    """Ajoute une personne sans smartphone, par son seul nom."""
    tontine = get_visible_tontine(request.user, pk)
    form = AddGuestForm(request.POST)
    if not form.is_valid():
        raise ValidationError(form.errors["name"])
    participation = services.add_guest(tontine, request.user, form.cleaned_data["name"])
    messages.success(
        request, f"{participation.user.display_name} fait maintenant partie du groupe. Un collecteur saisira ses paiements."
    )
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def member_remove(request, pk, participation_pk):
    tontine = get_visible_tontine(request.user, pk)
    participation = _get_participation(tontine, participation_pk)
    services.remove_member(tontine, request.user, participation)
    if participation.user_id == request.user.pk:
        messages.success(request, f"Tu as quitté « {tontine.name} ».")
        return redirect("dashboard")
    messages.success(request, f"{participation.user.display_name} a été retiré.")
    return redirect("tontine_detail", pk=pk)


@login_required
@handle_validation
def member_replace(request, pk, participation_pk):
    """Après le lancement : une autre personne prend la place d'un membre."""
    tontine = get_visible_tontine(request.user, pk)
    if not services.can_manage(tontine, request.user):
        raise PermissionDenied
    participation = _get_participation(tontine, participation_pk)
    try:
        start = services.takeover_round(participation)
    except ValidationError as exc:
        for message in _errors(exc):
            messages.error(request, message)
        return redirect("tontine_detail", pk=pk)
    form = ReplaceMemberForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            newcomer = services.replace_member(
                tontine, request.user, participation,
                new_user=form.user, guest_name=form.cleaned_data["name"],
            )
        except ValidationError as exc:
            for message in _errors(exc):
                form.add_error(None, message)
        else:
            messages.success(
                request, f"{newcomer.user.display_name} remplace {participation.user.display_name}."
            )
            return redirect("tontine_detail", pk=pk)
    return render(request, "tontines/member_replace.html", {
        "tontine": tontine, "participation": participation, "form": form, "start": start,
        "won_round": participation.rounds_won.first(),
        "already_paid": participation.contributions.filter(
            status=Contribution.Status.CONFIRMED
        ).aggregate(total=Sum("amount"))["total"] or 0,
    })


@login_required
@require_POST
@handle_validation
def member_role(request, pk, participation_pk):
    tontine = get_visible_tontine(request.user, pk)
    participation = _get_participation(tontine, participation_pk)
    services.set_member_role(tontine, request.user, participation, request.POST.get("role"))
    messages.success(request, "Rôle mis à jour.")
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def member_move(request, pk, participation_pk):
    """Monte ou descend un membre dans l'ordre de passage."""
    tontine = get_visible_tontine(request.user, pk)
    participation = _get_participation(tontine, participation_pk)
    ordered = list(
        tontine.active_participations().order_by("position", "joined_at", "id")
    )
    ordered.sort(key=lambda p: (p.position is None, p.position or 0, p.joined_at, p.id))
    ids = [p.pk for p in ordered]
    index = ids.index(participation.pk)
    target = index - 1 if request.POST.get("direction") == "up" else index + 1
    if 0 <= target < len(ids):
        ids[index], ids[target] = ids[target], ids[index]
        services.set_order(tontine, request.user, ids)
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def order_shuffle(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    services.shuffle_order(tontine, request.user)
    messages.success(request, "L'ordre de passage a été tiré au sort.")
    return redirect("tontine_detail", pk=pk)


# ---------------------------------------------------------------------------
# Tours et cotisations
# ---------------------------------------------------------------------------

def _payable(round_obj, status):
    """Ce que chaque membre doit encore, hors versement en attente. Une fois le tour
    clôturé, son bénéficiaire ne doit plus rien."""
    return {
        row["participation"].pk: row["remaining"]
        for row in status["rows"] if row["state"] in ("unpaid", "partial")
        and (round_obj.is_open or row["participation"].pk != round_obj.beneficiary_id)
    }


def _own_form(round_obj, user, data=None, status=None):
    """« J'ai payé » : chacun déclare son propre versement et en saisit le montant."""
    mine = services.get_participation(round_obj.tontine, user)
    if mine is None or (status is not None and mine.pk not in _payable(round_obj, status)):
        return None
    return ContributionForm(data, participations=[mine], fixed_participation=mine, auto_id="mon_%s")


def _collect_form(round_obj, user, data=None, status=None):
    """Un collecteur saisit le versement qu'un autre membre vient de lui remettre.
    À l'affichage (status fourni), on ne propose que ceux qui doivent encore quelque chose."""
    tontine = round_obj.tontine
    if not services.can_collect(tontine, user):
        return None
    payable = _payable(round_obj, status) if status is not None else None
    participations = [
        p for p in round_obj.members().select_related("user")
        if p.user_id != user.pk and (payable is None or p.pk in payable)
    ]
    if not participations:
        return None
    # Tout le monde doit la même somme : on la propose, sinon la cotisation entière.
    left = {payable[p.pk] for p in participations} if payable else set()
    default = left.pop() if len(left) == 1 else tontine.contribution_amount
    return ContributionForm(data, participations=participations, default_amount=default)


@login_required
def round_detail(request, pk):
    return _round_page(request, get_visible_round(request.user, pk))


def _round_page(request, round_obj, own_form=None, collect_form=None):
    """La page d'un tour. Un formulaire reçu est une saisie refusée, à montrer avec ses erreurs."""
    pk = round_obj.pk
    tontine = round_obj.tontine
    status = services.round_status(round_obj)
    can_record = services.accepts_payments(round_obj)
    # Ce qui attend une réponse d'abord ; le tri garde l'ordre de passage ensuite.
    rows = sorted(status["rows"], key=lambda row: row["state"] != "pending")
    can_review_own = services.can_review_own(tontine, request.user)
    can_collect = services.can_collect(tontine, request.user)
    for row in rows:
        own = row["participation"].user_id == request.user.pk
        row["can_review"] = can_review_own if own else can_collect
        for c in row["contributions"]:
            c.can_change = services.can_change(c, round_obj)
        # Après la clôture, sa propre part manquante n'est pas une dette du bénéficiaire.
        row["is_debt"] = not round_obj.is_open and row["participation"].pk != round_obj.beneficiary_id
    context = {
        "round": round_obj,
        "tontine": tontine,
        "status": status,
        "rows": rows,
        "to_confirm": [
            c for row in rows if row["can_review"]
            for c in row["contributions"] if c.status == Contribution.Status.PENDING
        ] if can_record else [],
        "can_manage": services.can_manage(tontine, request.user),
        "my_row": next(
            (r for r in status["rows"] if r["participation"].user_id == request.user.pk), None
        ),
        "is_beneficiary": round_obj.beneficiary.user_id == request.user.pk,
        "earlier_open": tontine.rounds.filter(
            status=Round.Status.OPEN, number__lt=round_obj.number
        ).first(),
        "can_collect": services.can_collect(tontine, request.user),
        "own_form": (own_form or _own_form(round_obj, request.user, status=status)) if can_record else None,
        "form": (collect_form or _collect_form(round_obj, request.user, status=status)) if can_record else None,
        "reject_form": RejectForm(),
        "reminders": reminders.for_round(
            round_obj, status, request.user, request.build_absolute_uri(reverse("round_detail", args=[pk]))
        ) if can_record and services.can_collect(tontine, request.user) else None,
        "rejected": round_obj.contributions.filter(
            status__in=[Contribution.Status.REJECTED, Contribution.Status.CANCELLED]
        ).select_related("participation__user", "reviewed_by"),
        "previous_round": tontine.rounds.filter(number=round_obj.number - 1).first(),
        "next_round": tontine.rounds.filter(number=round_obj.number + 1).first(),
    }
    return render(request, "tontines/round_detail.html", context)


@login_required
@require_POST
@handle_validation
def contribution_add(request, pk):
    round_obj = get_visible_round(request.user, pk)
    mine = services.get_participation(round_obj.tontine, request.user)
    own = mine is not None and (
        request.POST.get("participation") == str(mine.pk)
        or not services.can_collect(round_obj.tontine, request.user)
    )
    form = (_own_form if own else _collect_form)(round_obj, request.user, request.POST)
    if form is None:
        raise PermissionDenied
    refused = {"own_form" if own else "collect_form": form}
    if not form.is_valid():
        return _round_page(request, round_obj, **refused)
    participation = get_object_or_404(
        Participation, pk=form.cleaned_data["participation"], tontine=round_obj.tontine
    )
    try:
        contribution = services.record_contribution(
            round_obj,
            request.user,
            participation,
            amount=form.cleaned_data["amount"],
            method=form.cleaned_data["method"],
            paid_on=form.cleaned_data["paid_on"],
            reference=form.cleaned_data["reference"],
        )
    except ValidationError as exc:
        # Une erreur de saisie s'affiche sous son champ, sans rien effacer.
        if not hasattr(exc, "error_dict"):
            raise
        form.add_error(None, exc)
        return _round_page(request, round_obj, **refused)
    if contribution.status == Contribution.Status.CONFIRMED:
        messages.success(request, "Cotisation enregistrée et confirmée.", extra_tags="fx-done")
    else:
        amount = format_money(contribution.amount, round_obj.tontine.currency)
        if services.can_review_own(round_obj.tontine, request.user):
            messages.success(request, f"{amount} déclarés, en attente. Tu es le seul collecteur : confirme ton paiement plus bas.", extra_tags="fx-sent")
        else:
            messages.success(request, f"{amount} déclarés. Ton paiement est en attente : un collecteur doit le confirmer.", extra_tags="fx-sent")
    # Sans ancre, le navigateur garderait celle du formulaire et cacherait le message.
    return redirect(f"{reverse('round_detail', args=[round_obj.pk])}#top")


def _get_contribution(user, pk):
    contribution = get_object_or_404(
        Contribution.objects.select_related("round__tontine"), pk=pk
    )
    if not services.can_view(contribution.round.tontine, user):
        raise Http404
    return contribution


@login_required
@require_POST
@handle_validation
def contribution_confirm(request, pk):
    contribution = _get_contribution(request.user, pk)
    services.review_contribution(contribution, request.user, approve=True)
    messages.success(request, "Cotisation confirmée.", extra_tags="fx-done")
    return safe_next(request) or redirect("round_detail", pk=contribution.round_id)


@login_required
@require_POST
@handle_validation
def contributions_confirm(request):
    """« Tout confirmer » : seulement les versements affichés à l'écran."""
    ids = [int(value) for value in request.POST.getlist("contribution") if value.isdecimal()]
    done = services.confirm_contributions(request.user, ids)
    if done:
        messages.success(request, f"{done} paiement{'s' if done > 1 else ''} confirmé{'s' if done > 1 else ''}.", extra_tags="fx-done")
    else:
        messages.info(request, "Ces paiements ont déjà été traités.")
    return safe_next(request) or redirect("dashboard")


@login_required
@require_POST
@handle_validation
def contribution_reject(request, pk):
    contribution = _get_contribution(request.user, pk)
    form = RejectForm(request.POST)
    reason = form.data.get("reason", "")
    services.review_contribution(contribution, request.user, approve=False, reason=reason)
    messages.success(request, "Cotisation rejetée. Le membre peut la déclarer à nouveau.")
    return safe_next(request) or redirect("round_detail", pk=contribution.round_id)


@login_required
@require_POST
@handle_validation
def contribution_cancel(request, pk):
    contribution = _get_contribution(request.user, pk)
    services.cancel_contribution(contribution, request.user, request.POST.get("reason", ""))
    messages.success(request, "Cotisation annulée. Tu peux la saisir à nouveau.")
    return redirect("round_detail", pk=contribution.round_id)


@login_required
@require_POST
@handle_validation
def round_receive(request, pk):
    round_obj = get_visible_round(request.user, pk)
    services.confirm_receipt(round_obj, request.user)
    messages.success(request, "Merci ! La réception de la cagnotte est inscrite au journal.", extra_tags="fx-receive")
    return redirect("round_share", pk=pk)


@login_required
def round_share(request, pk):
    """Image « C'est mon tour ! » à partager, une fois la cagnotte reçue."""
    round_obj = get_visible_round(request.user, pk)
    if round_obj.beneficiary.user_id != request.user.pk or not round_obj.received_at:
        raise Http404
    parts = faces.decode(request.user.portrait)
    return render(request, "tontines/round_share.html", {
        "round": round_obj,
        "tontine": round_obj.tontine,
        "collected": services.round_status(round_obj)["handed"],
        "home_url": request.build_absolute_uri(reverse("discover")),
        "face_layers": faces.layers(parts) if parts else [],
    })


@login_required
@require_POST
@handle_validation
def round_close(request, pk):
    round_obj = get_visible_round(request.user, pk)
    services.close_round(round_obj, request.user)
    messages.success(request, f"Tour {round_obj.number} clôturé.")
    return redirect("round_detail", pk=round_obj.pk)
