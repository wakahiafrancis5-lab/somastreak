import random
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts.models import User
from live import notify
from live.consumers import nudge_news
from study import services as study
from study.game import NUDGES, XP_QUIZ
from study.models import Course, DayLog, Material, Question
from study.views import celebrate, flash_errors

from . import challenges, services
from .forms import PactForm, RoomForm
from .models import Challenge, ChallengeEntry, Nudge, Pact, PactMember, Room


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
        "form": form, "rooms": Room.objects.filter(pk__in=request.user.rooms.all()).annotate(n=Count("members")).order_by("-created")})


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
    members = [row["u"] for row in rows]
    return render(request, "rooms/room.html", {
        "n_online": sum(u.online or u.studying_now for u in members),
        "challenges": [challenges.board(c, members, request.user) for c in r.challenges.select_related("creator", "winner")[:5]],
        "sources": Course.objects.filter(students__in=members).distinct().prefetch_related(
            Prefetch("materials", Material.objects.filter(hidden=False).order_by("order", "created"), to_attr="shown")),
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
        notify.room_changed(r)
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
    if left:
        notify.room_changed(r)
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
            notify.room_changed(r)
            messages.success(request, "Removed.")
    return redirect("room", pk)


# ---------- challenges ----------
@login_required
@require_POST
def new_challenge(request, pk):
    r = my_room(request, pk)
    if r.challenges.filter(settled=False, ends__gt=timezone.now()).count() >= 5:
        messages.error(request, "Five challenges are already running. Finish those first, warrior.")
        return redirect("room", pk)
    kind, _, key = request.POST.get("source", "").partition("-")
    material = course = None
    if key.isdigit():
        if kind == "m":
            material = get_object_or_404(Material.objects.visible_to(request.user).select_related("course"), pk=key)
            course = material.course
        elif kind == "c":
            course = get_object_or_404(Course, pk=key)
    if not course:
        messages.error(request, "Pick what the challenge is about.")
        return redirect("room", pk)
    count = 10 if request.POST.get("count") == "10" else 5
    hours = {"24": 24, "72": 72, "168": 168}.get(request.POST.get("hours"), 24)
    ids = challenges.pick(material, course, count)
    if len(ids) < 3:
        messages.error(request, "Not enough questions for that yet. Try other notes, try again in a few minutes, or write some questions on the course page.")
        return redirect("room", pk)
    title = f"{course.code}: {material.title}" if material else f"{course.code} {course.title}"
    c = Challenge.objects.create(room=r, creator=request.user, title=title[:160], questions=ids, ends=timezone.now() + timedelta(hours=hours))
    notify.room_changed(r)
    notify.tell(r.members.exclude(pk=request.user.pk), title=f"⚔️ {request.user.first} challenged {r.name}", body=title[:120], url=f"/challenges/{c.pk}/")
    messages.success(request, "Challenge is live. Go first, before they accuse you of something.")
    return redirect("challenge", c.pk)


def my_challenge(request, pk):
    return get_object_or_404(Challenge.objects.select_related("room", "creator", "winner"), pk=pk, room__members=request.user)


@login_required
def challenge(request, pk):
    c = my_challenge(request, pk)
    entry = c.entries.filter(user=request.user).first()
    if c.open and not (entry and entry.finished):
        if request.method == "POST":
            entry, _ = ChallengeEntry.objects.get_or_create(challenge=c, user=request.user)
        if entry:
            qs = challenges.finish_if_done(c, entry)
            if qs:
                for q in qs:
                    q.shuffled = random.sample(q.options, len(q.options))
                return render(request, "rooms/play.html", {"c": c, "qs": qs, "done": len(entry.answers), "total": len(entry.answers) + len(qs)})
    return render(request, "rooms/challenge.html", {"c": c, "b": challenges.board(c, list(c.room.members.all()), request.user)})


@login_required
@require_POST
def challenge_answer(request, pk, qid):
    c = my_challenge(request, pk)
    q = get_object_or_404(Question, pk=qid)
    pick = request.POST.get("pick")
    if pick not in dict(q.options) or qid not in c.questions:
        return JsonResponse({}, status=400)
    ok = pick == q.correct
    with transaction.atomic():
        entry = ChallengeEntry.objects.select_for_update().filter(challenge=c, user=request.user, finished__isnull=True).first()
        if not entry or not c.open:
            return JsonResponse({}, status=409)
        ok = entry.answers.setdefault(str(qid), ok)  # the first answer is the one that counts
        entry.save(update_fields=["answers"])
        left = challenges.finish_if_done(c, entry)
    ev = study.record(request.user, "quiz_correct", XP_QUIZ) if ok else []
    if not left:
        notify.room_changed(c.room)
        celebrate(request, ev)
        ev = []
    return JsonResponse({"ok": ok, "correct": q.correct, "why": q.why, "events": ev})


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
        notify.room_changed(r)
        notify.tell(r.members.exclude(pk=request.user.pk), title=f"💰 {request.user.first} opened a bet in {r.name}",
                    body=f"{settings.CURRENCY} {p.stake} each. Join before it starts.", url=f"/rooms/{r.pk}/")
        messages.success(request, "Bet is open. Friends must join before it starts.")
    else:
        flash_errors(request, form)
    return redirect("room", pk)


@login_required
@require_POST
def pact_action(request, pk, action):
    p = get_object_or_404(Pact, pk=pk, room__members=request.user)
    room = p.room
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
    notify.room_changed(room)
    return redirect("room", room.pk)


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
            n = Nudge.objects.create(sender=request.user, to=to, text=text, date=timezone.localdate())
        celebrate(request, study.record(request.user, "nudges_sent"))
        news = nudge_news(n)
        news.pop("t")
        phones = notify.tell([to], **news)
        messages.success(request, f"{to.first} is looking at it right now." if to.online else f"Sent to {to.first}'s phone." if phones
                         else f"{to.first} is offline without notifications on. They'll get it when they open the app.")
    except IntegrityError:
        messages.error(request, "One nudge a day each. This is motivation, not harassment.")
    room_id = request.POST.get("room", "")
    return redirect("room", int(room_id)) if room_id.isdigit() else redirect("person", uid)
