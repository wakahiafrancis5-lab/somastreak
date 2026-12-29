"""Quizzes on what a student just read: making the questions, choosing them, marking them."""
import difflib
import logging
import random
import re
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from live import notify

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


def _words(text):
    return re.findall(r"[a-z]+", text.lower())


def repeats(row, old):
    """Is this question one of the old (text, right answer) pairs again, word for word or with only the numbers changed?"""
    a = _words(row["text"])
    for text, answer in old:
        b = _words(text)
        if difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() < 0.93:
            continue
        # "Which statement is correct?" can be a new question if the answer is a new one.
        if len(a) >= 8 or _words(row["options"][row["correct"]]) == _words(answer):
            return True
    return False


def _write(material, block, **more):
    """Ask the AI for questions on a block and keep the ones that are really new. Returns how many."""
    ranges = pages.blocks(total_pages(material))
    if block >= len(ranges):
        return None
    first, last = ranges[block]
    # Hidden ones count too, so a question flagged as wrong doesn't come back.
    old = [(q.text, getattr(q, q.correct)) for q in Question.objects.filter(material=material, block=block).order_by("pk")]
    rows, keep = ai.write_questions(pages.page_parts(material, first, last), f"{material.course.code} {material.title}",
                                    old=[t for t, _ in old], **more), []
    for r in rows:
        if not repeats(r, old):
            keep.append(r)
            old.append((r["text"], r["options"][r["correct"]]))
    Question.objects.bulk_create([Question(
        course=material.course, material=material, block=block, page=min(last, max(first, first + r["page"] - 1)), ai=True,
        text=r["text"], **dict(zip("abcd", r["options"])), correct="abcd"[r["correct"]], why=r["why"]) for r in keep])
    return len(keep)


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
        if _write(material, block) is not None:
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


def sets_left(user):
    used = Checkpoint.objects.filter(user=user, fresh_on=timezone.localdate()).aggregate(n=Sum("fresh"))["n"] or 0
    return max(0, settings.QUIZ_SETS_PER_DAY - used)


def cook_more(user, material, block, missed=()):
    """Add new questions to a block somebody has used up. Everyone gets them. Returns 'ready', 'cooking', 'limit' or 'none'."""
    if not ai.enabled() or not Question.objects.filter(material=material, block=block, ai=True).exists():
        return "none"
    if not sets_left(user):
        return "limit"
    now = timezone.now()
    free = Q(more="") | Q(more="cooking", more_at__lt=now - timedelta(minutes=4)) | Q(more="failed", more_at__lt=now - timedelta(minutes=1))
    mine = PageSet.objects.filter(material=material, block=block)
    if not mine.filter(free).update(more="cooking", more_at=now):
        return "cooking" if mine.filter(more="cooking").exists() else "none"
    made = 0
    try:
        made = _write(material, block, missed=list(missed), batch=mine.values_list("batch", flat=True)[0])
    except ai.AIError as e:
        log.warning("No new questions for material %s block %s: %s", material.pk, block, e.kind)
    except Exception:
        log.exception("Couldn't make new questions")
    if not made:
        mine.update(more="failed", more_at=timezone.now())
        return "none"
    mine.update(more="", batch=F("batch") + 1)
    today, c = timezone.localdate(), Checkpoint.objects.filter(user=user, material=material, block=block)
    if not c.filter(fresh_on=today).update(fresh=F("fresh") + 1):
        c.update(fresh=1, fresh_on=today)
    return "ready"


def _ahead(user, material, block, missed):
    """Write the next questions while the student is still answering the last ones."""
    def work():
        try:
            cook_more(user, material, block, missed)
        finally:
            connection.close()
    transaction.on_commit(lambda: notify._beside(work))


def open_round(user, material, block, again=False):
    """Pick questions this student has never had. Returns (state, checkpoint, questions).

    state is 'ready', 'cooking' (ask again soon), 'limit' or 'none' (nothing new). Old questions only come back with again=True."""
    c, _ = Checkpoint.objects.get_or_create(user=user, material=material, block=block)
    live = [int(k) for k in c.answers]
    if live and None in c.answers.values():  # they left halfway: carry on with the same ones
        left = [q for q in Question.objects.filter(pk__in=[k for k in live if c.answers[str(k)] is None], hidden=False)]
        if left:
            return "ready", c, left
    missed = list(Question.objects.filter(pk__in=[int(k) for k, ok in c.answers.items() if ok is False]).values_list("text", flat=True))

    def split():
        pool = list(questions_for(material, block))
        return [q for q in pool if q.pk not in c.seen], [q for q in pool if q.pk in c.seen]
    new, had = split()
    state = "ready"
    if len(new) < ROUND and not again:
        state = cook_more(user, material, block, missed)
        if state == "cooking":
            return state, c, []
        new, had = split()
    if again:
        chosen = sorted(had, key=lambda q: c.seen.index(q.pk))[:ROUND]  # the ones from longest ago
    else:
        random.shuffle(new)
        chosen = new[:ROUND]
    if not chosen:
        return ("limit" if state == "limit" else "none"), c, []
    first = not c.seen
    ids = [q.pk for q in chosen]
    c.answers = {str(k): None for k in ids}
    c.seen = [k for k in c.seen if k not in ids] + ids
    c.save(update_fields=["answers", "seen"])
    if not first and not again and state == "ready" and len(new) - len(chosen) < ROUND:
        _ahead(user, material, block, missed)
    random.shuffle(chosen)
    return "ready", c, chosen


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
