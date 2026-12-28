"""Quizzes on what a student just read: making the questions, choosing them, marking them."""
import logging
import random
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import ai, game, pages, services
from .models import Checkpoint, MaterialProgress, PageSet, Question

log = logging.getLogger(__name__)
ROUND = 3
PASS = 2


def total_pages(material):
    try:
        return len(pages.page_map(material))
    except Exception:
        log.exception("Couldn't count the pages of material %s", material.pk)
        return 0


def by_students(course):
    return course.questions.filter(ai=False, hidden=False)


def available(material):
    return ai.enabled() or by_students(material.course).count() >= ROUND


def cook(material, block):
    """Make sure a block has questions. Returns 'ready', 'cooking' or 'none'. Can take half a minute."""
    if not ai.enabled():
        return "ready" if by_students(material.course).count() >= ROUND else "none"
    s, _ = PageSet.objects.get_or_create(material=material, block=block)
    if s.state == "ready":
        return "ready"
    now = timezone.now()
    free = Q(state="new") | Q(state="cooking", updated__lt=now - timedelta(minutes=4)) | Q(state="failed", updated__lt=now - timedelta(minutes=5))
    if not PageSet.objects.filter(free, pk=s.pk).update(state="cooking", updated=now):
        s.refresh_from_db()
        return {"cooking": "cooking", "ready": "ready"}.get(s.state, "none")
    state = "failed"
    try:
        ranges = pages.blocks(total_pages(material))
        if block < len(ranges):
            first, last = ranges[block]
            rows = ai.write_questions(pages.page_parts(material, first, last), f"{material.course.code} {material.title}")
            Question.objects.bulk_create([Question(
                course=material.course, material=material, block=block, page=min(last, max(first, first + r["page"] - 1)), ai=True,
                text=r["text"], **dict(zip("abcd", r["options"])), correct="abcd"[r["correct"]], why=r["why"]) for r in rows])
            state = "ready"
    except ai.AIError as e:
        log.warning("No questions for material %s block %s: %s", material.pk, block, e.kind)
    except Exception:
        log.exception("Couldn't make questions")
    PageSet.objects.filter(pk=s.pk).update(state=state, updated=timezone.now())
    return "ready" if state == "ready" else "none"


def questions_for(material, block):
    mine = Question.objects.filter(material=material, block=block, hidden=False)
    return mine if mine.exists() else by_students(material.course)


def open_round(user, material, block):
    """Pick questions this student hasn't had, or the ones they got wrong. Returns (checkpoint, questions)."""
    c, _ = Checkpoint.objects.get_or_create(user=user, material=material, block=block)
    live = [int(k) for k in c.answers]
    if live and None in c.answers.values():  # they left halfway: carry on with the same ones
        left = [q for q in Question.objects.filter(pk__in=[k for k in live if c.answers[str(k)] is None], hidden=False)]
        if left:
            return c, left
    pool = list(questions_for(material, block))
    random.shuffle(pool)
    wrong = {int(k) for k, ok in c.answers.items() if ok is False}
    pool.sort(key=lambda q: (q.pk in c.seen and q.pk not in wrong, q.pk in c.seen))
    chosen = pool[:ROUND]
    c.answers = {str(q.pk): None for q in chosen}
    c.seen = list({*c.seen, *(q.pk for q in chosen)})
    c.save()
    return c, chosen


def mark(user, checkpoint_id, question, ok):
    """Record one answer. Returns (result or None, events) once the round is over."""
    with transaction.atomic():
        c = Checkpoint.objects.select_for_update().filter(pk=checkpoint_id, user=user).first()
        key = str(question.pk)
        if not c or c.answers.get(key, "gone") is not None:
            return None, []
        c.answers[key] = ok
        # A question hidden or deleted halfway can't be answered any more, so it doesn't count.
        alive = {str(k) for k in Question.objects.filter(pk__in=list(c.answers), hidden=False).values_list("pk", flat=True)}
        c.answers = {k: v for k, v in c.answers.items() if v is not None or k in alive}
        if None in c.answers.values():
            c.save()
            return None, []
        total, score = len(c.answers), sum(c.answers.values())
        c.tries += 1
        good = score >= min(PASS, total)
        first = good and not c.passed
        c.passed = c.passed or good
        c.save()
    ev = services.record(user, None, game.XP_CHECKPOINT) if first else []
    return {"score": score, "total": total, "passed": good, "tries": c.tries}, ev


def track(user, material_id, seen, page, total, gained):
    """Add time to the pages that were on screen, then decide whether a checkpoint is due."""
    p = MaterialProgress.objects.filter(user=user, material=material_id).select_related("material__course").first()
    if not p or not total or not 1 <= page <= total <= 5000:
        return {}
    left = gained
    for k, sec in list(seen.items())[:60] if isinstance(seen, dict) else []:
        if str(k).isdigit() and 1 <= int(k) <= total and isinstance(sec, (int, float)) and sec > 0 and left > 0:
            sec = min(sec, left)  # never more than the server's own clock allows
            left -= sec
            p.page_seconds[str(int(k))] = round(p.page_seconds.get(str(int(k)), 0) + sec, 1)
    p.page, p.pages = page, total
    p.save(update_fields=["page", "pages", "page_seconds", "updated"])
    read, out = p.pages_read, {"read": len(p.pages_read)}
    if not available(p.material):
        return out
    met = set(Checkpoint.objects.filter(user=user, material=material_id).values_list("block", flat=True))
    cooked = set(PageSet.objects.filter(material=material_id).exclude(state="new").values_list("block", flat=True))
    for i, (a, b) in enumerate(pages.blocks(total)):
        done = sum(1 for n in range(a, b + 1) if n in read)
        size = b - a + 1
        if i in met:
            continue
        if done >= max(1, round(size * 0.8)) and (page > b or done == size) and "due" not in out:
            out["due"] = i
        elif done * 2 >= size and i not in cooked and ai.enabled() and "cook" not in out:
            out["cook"] = i
    return out


def overview(user, material):
    """{block: passed?} for the blocks this student has met. The reader draws the list once it knows the page count."""
    return dict(Checkpoint.objects.filter(user=user, material=material).values_list("block", "passed"))


def asks_left(user):
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return max(0, settings.ASK_PER_DAY - user.asks.filter(created__gte=start).count())
