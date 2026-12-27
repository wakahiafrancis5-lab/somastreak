import random
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts.models import User
from study import services as study
from study.game import NUDGES
from study.models import DayLog
from study.views import celebrate, flash_errors

from . import services
from .forms import PactForm, RoomForm
from .models import Nudge, Pact, PactMember, Room


def my_room(request, pk):
    return get_object_or_404(Room, pk=pk, members=request.user)


@login_required
def rooms(request):
    form = RoomForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        r.owner = request.user
        r.save()
        r.members.add(request.user)
        messages.success(request, "Room open. Now drag your friends in with the invite link.")
        return redirect("room", r.pk)
    return render(request, "rooms/rooms.html", {
        "form": form, "rooms": Room.objects.filter(pk__in=request.user.rooms.all()).annotate(n=Count("members"))})


@login_required
def room(request, pk):
    r = my_room(request, pk)
    today = timezone.localdate()
    rows = study.progress_rows(r.members.all())
    span = [today - timedelta(days=i) for i in range(6, -1, -1)]
    logs = {(x.user_id, x.date): x for x in DayLog.objects.filter(user__in=r.members.all(), date__gte=span[0])}
    nudged = set(Nudge.objects.filter(sender=request.user, date=today).values_list("to_id", flat=True))
    for row in rows:
        row["days"] = [{"d": d, "log": logs.get((row["u"].pk, d))} for d in span]
        row["nudged"] = row["u"].pk in nudged
    rows.sort(key=lambda x: (-x["log"].percent, -x["seconds"]))
    boards = [services.scoreboard(p) for p in r.pacts.all()[:10]]
    for b in boards:
        b["me"] = next((p for p in b["players"] if p.user_id == request.user.pk), None)
    return render(request, "rooms/room.html", {
        "r": r, "rows": rows, "boards": boards, "nudges": random.sample(NUDGES, 4),
        "pact_form": PactForm(initial={"start": today + timedelta(days=1), "stake": 200}),
        "invite": request.build_absolute_uri(f"/join/{r.code}/")})


@login_required
def report(request, pk):
    r = my_room(request, pk)
    d = parse_date(f"{request.GET.get('month', '')}-01") if request.GET.get("month") else None
    d = d or timezone.localdate()
    return render(request, "rooms/report.html", {"r": r, **services.month_report(r, d.year, d.month)})


@login_required
def join_room(request, code):
    r = get_object_or_404(Room, code=code.upper())
    if r.members.filter(pk=request.user.pk).exists():
        return redirect("room", r.pk)
    if request.method == "POST":
        r.members.add(request.user)
        messages.success(request, f"Welcome to {r.name}. They can all see your progress now. No pressure.")
        return redirect("room", r.pk)
    return render(request, "rooms/join.html", {"r": r, "n": r.members.count()})


@login_required
@require_POST
def enter_code(request):
    code = request.POST.get("code", "").strip().rstrip("/").split("/")[-1].upper()
    if not Room.objects.filter(code=code).exists():
        messages.error(request, "No room has that code. Check it with your friend.")
        return redirect("rooms")
    return redirect("join_room", code)


@login_required
@require_POST
def leave(request, pk):
    r = my_room(request, pk)
    if PactMember.objects.filter(user=request.user, pact__room=r, pact__end__gte=timezone.localdate(),
                                 broke_on__isnull=True).exists():
        messages.error(request, "You're in a live bet here. You can't leave until it ends. Nice try.")
        return redirect("room", pk)
    r.members.remove(request.user)
    left = r.members.order_by("pk").first()
    if not left:
        r.delete()
    elif r.owner_id == request.user.pk:
        r.owner = left
        r.save()
    messages.success(request, "You left the room. They noticed.")
    return redirect("rooms")


@login_required
@require_POST
def kick(request, pk, uid):
    r = get_object_or_404(Room, pk=pk, owner=request.user)
    if uid != request.user.pk:
        if PactMember.objects.filter(user=uid, pact__room=r, pact__end__gte=timezone.localdate()).exists():
            messages.error(request, "They're in a live bet. Let it finish first.")
        else:
            r.members.remove(uid)
            messages.success(request, "Removed.")
    return redirect("room", pk)


# ---------- bets ----------
def needs_pin(request, back):
    """With money on the line, a name and a reg number are not enough proof of who you are."""
    if request.user.pin:
        return None
    messages.error(request, "Set a PIN before you bet, so nobody can log in as you. It takes five seconds.")
    return redirect(f"/me/?next={back}#pin")


@login_required
@require_POST
def new_pact(request, pk):
    r = my_room(request, pk)
    if stop := needs_pin(request, f"/rooms/{pk}/"):
        return stop
    form = PactForm(request.POST)
    if form.is_valid():
        form.instance.room, form.instance.creator = r, request.user
        p = form.save()
        PactMember.objects.create(pact=p, user=request.user)
        messages.success(request, "Bet is open. Friends must join before it starts.")
    else:
        flash_errors(request, form)
    return redirect("room", pk)


@login_required
@require_POST
def pact_action(request, pk, action):
    p = get_object_or_404(Pact, pk=pk, room__members=request.user)
    if action == "join" and p.state == "open":
        if stop := needs_pin(request, f"/rooms/{p.room_id}/"):
            return stop
        PactMember.objects.get_or_create(pact=p, user=request.user)
        messages.success(request, "You're in. May the laziest one pay.")
    elif action == "quit" and p.state == "open":
        p.players.filter(user=request.user).delete()
        if not p.players.exists():
            p.delete()
        messages.success(request, "You backed out. We will remember this.")
    elif action == "settle":
        entry = get_object_or_404(p.players, pk=request.POST.get("player") or 0, broke_on__isnull=False)
        # The person who owes can't mark their own fine as paid.
        if entry.user_id == request.user.pk or not p.players.filter(user=request.user).exists():
            messages.error(request, "Someone else in the bet has to confirm the payment.")
        else:
            entry.settled = True
            entry.save(update_fields=["settled"])
            messages.success(request, f"{entry.user.first} has paid. Honour restored.")
    return redirect("room", p.room_id)


@login_required
@require_POST
def nudge(request, uid):
    to = get_object_or_404(User, pk=uid)
    if not study.share_room(request.user, to):
        raise Http404
    text = request.POST.get("text")
    if text not in NUDGES:
        text = random.choice(NUDGES)
    try:
        with transaction.atomic():
            Nudge.objects.create(sender=request.user, to=to, text=text, date=timezone.localdate())
        celebrate(request, study.record(request.user, "nudges_sent"))
        messages.success(request, f"{to.first} has been poked.")
    except IntegrityError:
        messages.error(request, "One nudge a day each. This is motivation, not harassment.")
    room_id = request.POST.get("room", "")
    return redirect("room", int(room_id)) if room_id.isdigit() else redirect("person", uid)
