import random

from django.db import transaction
from django.utils import timezone

from accounts.models import User
from study import checkpoints, pages
from study.game import COINS_CHALLENGE
from study.models import Question
from study.remarks import about

from .models import Challenge


def pick(material, course, count):
    """Question ids for a challenge. May ask the AI for more, so it can take a while."""
    found = []
    if material:
        blocks = list(range(len(pages.blocks(checkpoints.total_pages(material)))))
        random.shuffle(blocks)
        have = {b: list(Question.objects.filter(material=material, block=b, hidden=False).values_list("pk", flat=True)) for b in blocks}
        cooked = 0
        for b in blocks:
            if len(found) >= count:
                break
            if not have[b] and cooked < 2:
                cooked += 1
                if checkpoints.cook(material, b) == "ready":
                    have[b] = list(Question.objects.filter(material=material, block=b, hidden=False).values_list("pk", flat=True))
            found += have[b]
    if len(found) < count:
        extra = course.questions.filter(hidden=False).exclude(pk__in=found)
        if material:  # don't mix in other notes unless classmates wrote the questions
            extra = extra.filter(ai=False)
        found += random.sample(ids := list(extra.values_list("pk", flat=True)), min(len(ids), count - len(found)))
    random.shuffle(found)
    return found[:count]


def questions(ch):
    alive = {q.pk: q for q in Question.objects.filter(pk__in=ch.questions, hidden=False)}
    return [alive[i] for i in ch.questions if i in alive]


def finish_if_done(ch, entry):
    left = [q for q in questions(ch) if str(q.pk) not in entry.answers]
    if not left and not entry.finished:
        entry.finished = timezone.now()
        entry.save(update_fields=["finished"])
    return left


def settle(ch, members, entries):
    """Close it when everyone is done or time is up, and pay the winner once."""
    everyone = members and all(u.pk in entries and entries[u.pk].finished for u in members)
    if ch.settled or not (everyone or timezone.now() >= ch.ends):
        return
    done = [e for e in entries.values() if e.finished]
    best = min(done, key=lambda e: (-e.score, e.seconds), default=None)
    winner = best.user if best and best.score and len(done) > 1 else None
    with transaction.atomic():
        if Challenge.objects.filter(pk=ch.pk, settled=False).update(settled=True, winner=winner) and winner:
            w = User.objects.select_for_update().get(pk=winner.pk)
            w.coins += COINS_CHALLENGE
            w.save(update_fields=["coins"])
    ch.refresh_from_db()


def board(ch, members, me):
    entries = {e.user_id: e for e in ch.entries.select_related("user")}
    settle(ch, members, entries)
    total = len(questions(ch))
    rows = []
    for u in members:
        e = entries.get(u.pk)
        if e and e.finished:
            share = e.score / total if total else 0
            kind = "high" if share >= 0.8 else "mid" if share >= 0.5 else "low"
        else:
            kind = "waiting" if ch.open else "ran"
        rows.append({"u": u, "e": e if e and e.finished else None, "line": about(kind, u, ch.pk), "ran": kind == "ran"})
    rows.sort(key=lambda r: (r["e"] is None, -(r["e"].score if r["e"] else 0), r["e"].seconds if r["e"] else 0))
    mine = entries.get(me.pk)
    done = bool(mine and mine.finished)
    # Scores stay covered until you've played, so nobody can wait to see how hard it is.
    return {"ch": ch, "rows": rows, "total": total, "done": done, "covered": ch.open and not done, "started": bool(mine)}
