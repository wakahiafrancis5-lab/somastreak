import calendar
from datetime import date, timedelta

from django.utils import timezone

from study import services as study
from study.models import DayLog


def judge(pact):
    """
    Mark whoever broke the bet. A day counts only if the daily goal was hit AND at least
    min_minutes were studied, so nobody can win with a 10-minute goal. Sick notes don't count.
    """
    last = pact.last_judged_day()
    players = list(pact.players.select_related("user").order_by("pk"))
    if last < pact.start:
        return players
    good = {}
    for uid, d in DayLog.objects.filter(
        user__in=[p.user_id for p in players], date__range=(pact.start, last),
        completed_at__isnull=False, seconds__gte=pact.min_minutes * 60,
    ).values_list("user_id", "date"):
        good.setdefault(uid, set()).add(d)
    for p in players:
        if p.broke_on:
            continue
        for i in range((last - pact.start).days + 1):
            d = pact.start + timedelta(days=i)
            if d not in good.get(p.user_id, ()):
                p.broke_on = d
                p.save(update_fields=["broke_on"])
                break
    if pact.state == "over" and len(players) > 1:
        for p in players:
            if not p.broke_on:
                study.award_badge(p.user, "pact")
    return players


def scoreboard(pact):
    players = judge(pact)
    alive = [p for p in players if not p.broke_on]
    out = [p for p in players if p.broke_on]
    return {
        "pact": pact, "players": players, "alive": alive, "out": out, "pot": pact.stake * len(out),
        "share": round(pact.stake * len(out) / len(alive), 2) if alive and out else 0,
        "void": pact.state != "open" and len(players) < 2,
    }


def month_report(room, year, month):
    """One row per member, one cell per day."""
    today = timezone.localdate()
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    logs = {}
    for x in DayLog.objects.filter(user__in=room.members.all(), date__range=(first, last)):
        logs.setdefault(x.user_id, {})[x.date] = x
    rows = []
    for u in room.members.all():
        mine, cells, run, best = logs.get(u.pk, {}), [], 0, 0
        joined = timezone.localtime(u.date_joined).date()
        for d in days:
            x = mine.get(d)
            if d > today or d < joined:
                state = "none"
            elif x and x.completed_at:
                state = "hit"
            elif d == today:
                state = "now"
            elif x and x.excused:
                state = "excused"
            else:
                state = "miss"
            run = run + 1 if state == "hit" else run if state in ("excused", "now") else 0
            best = max(best, run)
            cells.append({"d": d, "state": state, "minutes": x.minutes if x else 0})
        total = sum(c["minutes"] for c in cells)
        rows.append({"u": u, "cells": cells, "best": best, "hits": sum(c["state"] == "hit" for c in cells),
                     "misses": sum(c["state"] == "miss" for c in cells), "minutes": total})
    rows.sort(key=lambda r: (-r["hits"], -r["minutes"]))
    return {"rows": rows, "days": days, "first": first, "total": sum(r["minutes"] for r in rows),
            "prev": first - timedelta(days=1), "next": last + timedelta(days=1) if last < today else None}
