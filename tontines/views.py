from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import services
from .forms import AddMemberForm, ContributionForm, JoinForm, RejectForm, TontineForm
from .models import Contribution, Participation, Round, Tontine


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
    return render(request, "tontines/dashboard.html", services.dashboard_data(request.user))


@login_required
def tontine_list(request):
    members = (
        Participation.objects.filter(tontine=OuterRef("pk"), status=Participation.Status.ACTIVE)
        .order_by().values("tontine").annotate(n=Count("pk")).values("n")
    )
    all_tontines = services.visible_tontines(request.user).annotate(
        members_count=Coalesce(Subquery(members), 0)
    )
    filters = {
        "toutes": ("Toutes", Q()),
        "actives": ("Actives", Q(status=Tontine.Status.ACTIVE)),
        "organise": ("J'organise", Q(created_by=request.user)),
        "brouillons": ("Brouillons", Q(status=Tontine.Status.DRAFT)),
        "terminees": ("Terminées", Q(status__in=[Tontine.Status.COMPLETED, Tontine.Status.ARCHIVED])),
    }
    current = request.GET.get("filtre", "toutes")
    if current not in filters:
        current = "toutes"
    q = request.GET.get("q", "").strip()[:80]
    tontines = all_tontines.filter(filters[current][1])
    if q:
        tontines = tontines.filter(name__icontains=q)
    return render(request, "tontines/tontine_list.html", {
        "tontines": tontines.order_by("-created_at"),
        "filters": [(key, label, all_tontines.filter(cond).count()) for key, (label, cond) in filters.items()],
        "current": current,
        "q": q,
        "has_any": all_tontines.exists(),
    })


# ---------------------------------------------------------------------------
# Tontine
# ---------------------------------------------------------------------------

@login_required
def tontine_create(request):
    form = TontineForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            tontine = services.create_tontine(request.user, **form.cleaned_data)
        except ValidationError as exc:
            for message in _errors(exc):
                form.add_error(None, message)
            return render(request, "tontines/tontine_form.html", {"form": form, "limit_reached": True})
        messages.success(
            request,
            f"Tontine créée. Partage le code {tontine.invite_code} pour inviter les membres.",
        )
        return redirect("tontine_detail", pk=tontine.pk)
    return render(request, "tontines/tontine_form.html", {"form": form})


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
    context = {
        "tontine": tontine,
        "participations": participations,
        "rounds": rounds,
        "current_round": current,
        "current_status": services.round_status(current) if current else None,
        "can_manage": services.can_manage(tontine, user),
        "can_collect": services.can_collect(tontine, user),
        "my_participation": services.get_participation(tontine, user),
        "activation_problems": services.activation_problems(tontine) if tontine.is_draft else [],
        "add_member_form": AddMemberForm(),
        "roles": Participation.Role.choices,
        "recent_logs": tontine.audit_logs.select_related("actor")[:8],
    }
    return render(request, "tontines/tontine_detail.html", context)


@login_required
@handle_validation
def tontine_join(request):
    form = JoinForm(request.POST or request.GET or None)
    if request.method == "POST" and form.is_valid():
        tontine = services.join_by_code(request.user, form.cleaned_data["code"])
        messages.success(request, f"Bienvenue dans « {tontine.name} » !")
        return redirect("tontine_detail", pk=tontine.pk)
    return render(request, "tontines/join.html", {"form": form})


@login_required
@require_POST
@handle_validation
def tontine_activate(request, pk):
    tontine = get_visible_tontine(request.user, pk)
    services.activate_tontine(tontine, request.user)
    messages.success(request, "La tontine est lancée : les tours ont été générés.")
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
    messages.success(request, f"{form.user.username} a été ajouté.")
    return redirect("tontine_detail", pk=pk)


@login_required
@require_POST
@handle_validation
def member_remove(request, pk, participation_pk):
    tontine = get_visible_tontine(request.user, pk)
    participation = _get_participation(tontine, participation_pk)
    services.remove_member(tontine, request.user, participation)
    messages.success(request, f"{participation.user.username} a été retiré.")
    return redirect("tontine_detail", pk=pk)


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

def _contribution_form(round_obj, user, data=None):
    tontine = round_obj.tontine
    collector = services.can_collect(tontine, user)
    participations = list(tontine.active_participations().select_related("user"))
    mine = services.get_participation(tontine, user)
    if collector:
        return ContributionForm(
            data, participations=participations, default_amount=tontine.contribution_amount
        )
    if mine:
        return ContributionForm(
            data, participations=[mine], default_amount=tontine.contribution_amount,
            fixed_participation=mine,
        )
    return None


@login_required
def round_detail(request, pk):
    round_obj = get_visible_round(request.user, pk)
    tontine = round_obj.tontine
    status = services.round_status(round_obj)
    rows = []
    for participation in status["members"]:
        rows.append({
            "participation": participation,
            "contribution": status["contributions"].get(participation.pk),
        })
    can_record = tontine.status == Tontine.Status.ACTIVE and round_obj.is_open
    context = {
        "round": round_obj,
        "tontine": tontine,
        "status": status,
        "rows": rows,
        "can_collect": services.can_collect(tontine, request.user),
        "form": _contribution_form(round_obj, request.user) if can_record else None,
        "reject_form": RejectForm(),
        "rejected": round_obj.contributions.filter(
            status=Contribution.Status.REJECTED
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
    form = _contribution_form(round_obj, request.user, request.POST)
    if form is None:
        raise PermissionDenied
    if not form.is_valid():
        raise ValidationError([e for errors in form.errors.values() for e in errors])
    participation = get_object_or_404(
        Participation, pk=form.cleaned_data["participation"], tontine=round_obj.tontine
    )
    contribution = services.record_contribution(
        round_obj,
        request.user,
        participation,
        amount=form.cleaned_data["amount"],
        method=form.cleaned_data["method"],
        paid_on=form.cleaned_data["paid_on"],
        reference=form.cleaned_data["reference"],
    )
    if contribution.status == Contribution.Status.CONFIRMED:
        messages.success(request, "Cotisation enregistrée et confirmée.")
    else:
        messages.success(request, "Cotisation déclarée : un collecteur doit la confirmer.")
    return redirect("round_detail", pk=round_obj.pk)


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
    messages.success(request, "Cotisation confirmée.")
    return safe_next(request) or redirect("round_detail", pk=contribution.round_id)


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
def round_close(request, pk):
    round_obj = get_visible_round(request.user, pk)
    services.close_round(round_obj, request.user)
    messages.success(request, f"Tour {round_obj.number} clôturé.")
    return redirect("round_detail", pk=round_obj.pk)
