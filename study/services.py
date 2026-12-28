"""Business rules: timer, goals, streaks, quests, badges. Views stay thin and call into here."""
import random
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, F, Sum
from django.utils import timezone

from accounts.models import Badge, Peek, User

from . import game, remarks
from .models import DayLog, MaterialProgress, Question


def monday(d=None):
    d = d or timezone.localdate()
    return d - timedelta(days=d.weekday())


# ---------- days and streaks ----------
def _settle(u, today):
    """Deal with days missed since the last visit. u must be locked."""
    if not u.streak or not u.streak_date:
        return
    missed = (today - u.streak_date).days - 1
    if missed <= 0:
        return
    if missed <= u.sick_notes:
        for i in range(1, missed + 1):
            DayLog.objects.update_or_create(
                user=u, date=u.streak_date + timedelta(days=i),
                defaults={"excused": True}, create_defaults={"excused": True, "goal_minutes": u.goal_minutes},
            )
        u.sick_notes -= missed
        u.streak_date = today - timedelta(days=1)
    else:
        u.streak = 0
    u.save(update_fields=["sick_notes", "streak", "streak_date"])


def _locked(user):
    """Lock the student row and return (user, today's log)."""
    today = timezone.localdate()
    u = User.objects.select_for_update().get(pk=user.pk)
    _settle(u, today)
    log, _ = DayLog.objects.get_or_create(user=u, date=today, defaults={"goal_minutes": u.goal_minutes})
    return u, log


def today_log(user):
    """Today's log. Creating it freezes today's goal, so later changes can't rewrite today."""
    log = DayLog.objects.filter(user=user, date=timezone.localdate()).first()
    if log:
        return log
    with transaction.atomic():
        u, log = _locked(user)
    user.streak, user.streak_date, user.sick_notes = u.streak, u.streak_date, u.sick_notes
    return log


def change_goal(user, minutes):
    if minutes == user.goal_minutes:
        return ""
    today_log(user)
    lower = minutes < user.goal_minutes
    user.goal_minutes = minutes
    return ("New goal starts tomorrow. Today's goal stays. Nice try." if lower
            else "Bigger goal, starting tomorrow. Who are you trying to impress? Keep going.")


# ---------- rewards ----------
def _give(u, log, xp=0, coins=0):
    u.xp += xp
    log.xp += xp
    u.coins += coins


def _complete(u, log, now):
    log.completed_at = now
    u.streak = u.streak + 1 if u.streak_date == log.date - timedelta(days=1) else 1
    u.streak_date = log.date
    u.best_streak = max(u.best_streak, u.streak)
    xp = game.XP_GOAL + min(u.streak, 30)
    _give(u, log, xp, game.COINS_GOAL)
    ev = [{"type": "goal", "title": f"Day {u.streak}!", "text": f"{random.choice(remarks.GOAL)} +{xp} XP, +{game.COINS_GOAL} coins."}]
    if u.streak % game.SICK_NOTE_EVERY == 0 and u.sick_notes < game.MAX_SICK_NOTES:
        u.sick_notes += 1
        ev.append({"type": "gift", "title": "Free sick note 🩹", "text": f"{u.streak} days straight. One missed day is now covered."})
    return ev


def _amount(log, quest):
    if quest["field"] == "goal_hit":
        return int(bool(log.completed_at))
    v = getattr(log, quest["field"])
    return len(v) if isinstance(v, list) else v


def quests_for(user, log):
    pool = game.QUESTS
    if not Question.objects.exists():
        pool = [q for q in pool if q["key"] != "quiz5"]
    picks = random.Random(f"{user.pk}-{log.date}").sample(pool, 3)
    return [{**q, "have": min(_amount(log, q), q["target"]), "done": q["key"] in log.quests_done,
             "percent": min(100, 100 * _amount(log, q) // q["target"])} for q in picks]


def _quests(u, log):
    ev = []
    for q in quests_for(u, log):
        if not q["done"] and q["have"] >= q["target"]:
            log.quests_done = [*log.quests_done, q["key"]]
            _give(u, log, game.XP_QUEST, game.COINS_QUEST)
            ev.append({"type": "quest", "title": "Quest done", "text": f"{q['text']}. +{game.COINS_QUEST} coins."})
    return ev


def award_badge(u, key):
    _, new = Badge.objects.get_or_create(user=u, key=key)
    if not new:
        return []
    b = next(b for b in game.BADGES if b["key"] == key)
    return [{"type": "badge", "title": f"{b['icon']} {b['name']}", "text": b["how"]}]


def _badges(u, log):
    have = set(u.badges.values_list("key", flat=True))
    total = u.logs.exclude(pk=log.pk).aggregate(s=Sum("seconds"))["s"] or 0
    hours = (total + log.seconds) / 3600
    shared = u.materials.count()
    hour = timezone.localtime(log.completed_at).hour if log.completed_at else None
    earned = {
        "first": bool(log.completed_at), "s3": u.streak >= 3, "s7": u.streak >= 7, "s30": u.streak >= 30,
        "s100": u.streak >= 100, "h10": hours >= 10, "h50": hours >= 50, "share": shared >= 1, "share10": shared >= 10,
        "night": hour is not None and hour >= 22, "early": hour is not None and 4 <= hour < 8,
    }
    return [e for k, ok in earned.items() if ok and k not in have for e in award_badge(u, k)]


def _save(u, log):
    u.save(update_fields=["xp", "coins", "sick_notes", "streak", "streak_date", "best_streak", "last_beat_at"])
    log.save()


def record(user, field, xp=0, item=None):
    """Count one action (quiz answer, upload, nudge, opened material) and pay out whatever it unlocks."""
    with transaction.atomic():
        u, log = _locked(user)
        before = u.level
        if item is not None:
            if item in log.opened:
                return []
            log.opened = [*log.opened, item]
        elif field:
            setattr(log, field, getattr(log, field) + 1)
        _give(u, log, xp)
        ev = _quests(u, log) + _badges(u, log) + _level(u, before)
        _save(u, log)
    return ev


def _level(u, before):
    if u.level > before:
        return [{"type": "level", "title": f"Level {u.level}", "text": f"You are now a {u.level_title}."}]
    return []


# ---------- the timer ----------
def beat(user, material=None, start=False, stop=False, now=None):
    """
    The browser pings every BEAT_SECONDS while the page is visible and in use. The server credits the
    real time since the previous ping, so faking the clock or opening ten tabs earns nothing extra.
    """
    now = now or timezone.now()
    with transaction.atomic():
        u, log = _locked(user)
        before, ev, gained = u.level, [], 0
        if u.last_beat_at and not start:
            gap = (now - u.last_beat_at).total_seconds()
            if 0 < gap <= settings.BEAT_MAX_GAP:
                gained = int(gap)
        if stop:
            u.last_beat_at = None
        elif gained:
            u.last_beat_at += timedelta(seconds=gained)  # keep the fraction for next time
        elif start or not u.last_beat_at or (now - u.last_beat_at).total_seconds() > settings.BEAT_MAX_GAP:
            u.last_beat_at = now
        if gained:
            old = log.minutes
            log.seconds += gained
            _give(u, log, (log.minutes - old) * game.XP_PER_MINUTE)
            if material:
                MaterialProgress.objects.filter(user=u, material=material).update(
                    seconds=F("seconds") + gained, updated=now)
            if not log.completed_at and log.seconds >= log.goal_seconds:
                ev += _complete(u, log, now)
            if log.minutes != old or ev:
                ev += _quests(u, log) + _badges(u, log)
            ev += _level(u, before)
        _save(u, log)
    return {"gained": gained, "seconds": log.seconds, "goal": log.goal_seconds, "done": bool(log.completed_at),
            "streak": u.live_streak, "xp": u.xp, "coins": u.coins, "events": ev}


# ---------- shop ----------
def buy(user, item):
    with transaction.atomic():
        u = User.objects.select_for_update().get(pk=user.pk)
        key = item["key"]
        if key != "sick_note" and (key in u.owned or item["price"] == 0):
            u.hat = "" if u.hat == key else key
            u.save(update_fields=["hat"])
            return True, f"{item['name']} {'on' if u.hat else 'off'}. Looking sharp."
        if key == "sick_note" and u.sick_notes >= game.MAX_SICK_NOTES:
            return False, f"{game.MAX_SICK_NOTES} sick notes is the limit. The doctor is getting suspicious."
        if u.coins < item["price"]:
            return False, f"You need {item['price'] - u.coins} more coins. Coins come from studying. Funny, that."
        u.coins -= item["price"]
        if key == "sick_note":
            u.sick_notes += 1
        else:
            u.owned, u.hat = [*u.owned, key], key
        u.save(update_fields=["coins", "sick_notes", "owned", "hat"])
        return True, f"{item['name']} is yours."


# ---------- reading other people's progress ----------
def share_room(a, b):
    from rooms.models import Room
    return a.pk != b.pk and Room.objects.filter(members=a).filter(members=b).exists()


def mate_ids(viewer):
    """Everyone who shares a study room with this student. Only they see online status and last seen."""
    from rooms.models import Room
    return set(User.objects.filter(rooms__in=Room.objects.filter(members=viewer)).values_list("pk", flat=True))


def visible_ids(viewer):
    """Whose progress this student may see: their own, their rooms', and anyone they paid for today."""
    paid = viewer.peeks.filter(date=timezone.localdate()).values_list("target", flat=True)
    return {viewer.pk, *mate_ids(viewer), *paid}


def can_see(viewer, target):
    return viewer.is_staff or target.pk in visible_ids(viewer)


def buy_peek(viewer, target):
    """Returns (allowed, paid)."""
    with transaction.atomic():
        u = User.objects.select_for_update().get(pk=viewer.pk)
        if can_see(u, target):
            return True, False
        if u.coins < game.PEEK_PRICE:
            return False, False
        u.coins -= game.PEEK_PRICE
        u.save(update_fields=["coins"])
        Peek.objects.create(viewer=u, target=target, date=timezone.localdate())
        return True, True


def progress_rows(users):
    users = list(users)
    today = timezone.localdate()
    logs = {x.user_id: x for x in DayLog.objects.filter(user__in=users, date=today)}
    week = dict(DayLog.objects.filter(user__in=users, date__gte=monday(today)).order_by()
                .values_list("user_id").annotate(Sum("xp")))
    rows = []
    for u in users:
        log = logs.get(u.pk) or DayLog(user=u, date=today, goal_minutes=u.goal_minutes)
        rows.append({"u": u, "log": log, "seconds": log.seconds, "week_xp": week.get(u.pk, 0)})
    return rows


def heatmap(user, weeks=17):
    today = timezone.localdate()
    start = monday(today) - timedelta(weeks=weeks - 1)
    logs = {x.date: x for x in user.logs.filter(date__gte=start)}
    out = []
    for w in range(weeks):
        col = []
        for d in range(7):
            day = start + timedelta(days=7 * w + d)
            log = logs.get(day)
            if day > today:
                level = -1
            elif not log or not log.seconds:
                level = 0
            elif log.completed_at:
                level = 4 if log.seconds >= 1.5 * log.goal_seconds else 3
            else:
                level = 2 if log.percent >= 50 else 1
            col.append({"date": day, "level": level, "minutes": log.minutes if log else 0,
                        "excused": bool(log and log.excused)})
        out.append(col)
    return out


def lifetime(user):
    a = user.logs.aggregate(s=Sum("seconds"), hit=Count("completed_at"))
    return {"hours": round((a["s"] or 0) / 3600, 1), "hit": a["hit"], "shared": user.materials.count()}
