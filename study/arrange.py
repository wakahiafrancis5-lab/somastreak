"""
Puts a course's notes in reading order.

By name first, at once: lesson 2 goes before lesson 10, past papers go last. Then, if the AI helper is on, it reads
how each document starts and works out the real order, which also helps when the names say nothing. That happens in
the background a little after the last upload, so posting 40 files costs one request.
"""
import logging
import re
import threading
import time
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Max, Q
from django.utils import timezone

from live import notify

from . import ai, pages
from .models import Course, Material

log = logging.getLogger(__name__)
QUIET = 25                          # seconds without uploads before the AI starts
RETRY = timedelta(minutes=30)       # after a failure, such as the free quota running out
AGAIN = timedelta(minutes=10)       # between presses of "Arrange again"
STUCK = timedelta(minutes=6)
MOST = 150                          # documents in one request
LAST = {"cat": 1, "paper": 2}
SERIES = r"(?:lessons?|lectures?|lect?|weeks?|wk|chapters?|chap|ch|topics?|units?|modules?|parts?|notes?|slides?|l|w)"
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}


def name_key(m):
    """Sorts by the number in names like 'Lesson 2', 'WEEK_03', 'lec4', '5. Pumps' or 'Chapter IV'."""
    t = m.title.lower().replace("_", " ")
    code = r"[\s\-]*".join(re.escape(x) for x in m.course.code.lower().split())
    t = re.sub(rf"\b{code}(?![0-9a-z])", " ", t).strip()  # the course code is not a lesson number
    natural = [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|[^\d\s]+", t)]
    if m.kind == "paper":
        years = [int(y) for y in re.findall(r"(?:19|20)\d\d", t)]
        return 2, 0, -max(years, default=0), natural
    n = re.search(rf"\b{SERIES}[\s.:#-]*(\d{{1,2}})(?!\d)", t) or re.match(r"(\d{1,2})(?!\d)", t)
    number = int(n[1]) if n else None
    if number is None and (r := re.search(rf"\b{SERIES}[\s.:#-]*([ivx]+)\b", t)):
        number = ROMAN.get(r[1])
    return LAST.get(m.kind, 0), number is None, number or 0, natural


def _store(materials, topics=None):
    for i, m in enumerate(materials):
        m.order = 10 * (i + 1)
        if topics is not None:
            m.topic = topics.get(m.pk, m.topic)
    # Not .save(): titles and the rest may have changed meanwhile.
    Material.objects.bulk_update(materials, ["order", "topic"] if topics is not None else ["order"])


def by_name(course):
    _store(sorted(course.materials.select_related("course"), key=name_key))


# ---------- when to do it ----------
def changed(course):
    """Call after notes were added to a course."""
    now = timezone.now()
    course.refresh_from_db()
    if not course.auto_order:
        end = course.materials.aggregate(m=Max("order"))["m"] or 0
        course.materials.filter(order=100, created__gt=course.arranged_at or course.changed_at or now).update(order=min(end + 10, 32000))  # new ones wait at the end of the admin's order
        return
    if not course.arranged_ai or not ai.enabled():
        by_name(course)
        Course.objects.filter(pk=course.pk).update(arranged_at=now, arranged_ai=False)
    else:
        course.materials.filter(created__gt=course.arranged_at).update(order=30000)  # at the end until the AI has looked
    Course.objects.filter(pk=course.pk).update(changed_at=now)
    if ai.enabled():
        _soon(course.pk, now, QUIET)


def _wants(course):
    return course.auto_order and (not course.arranged_at or (ai.enabled() and (
        not course.arranged_ai or (course.changed_at and course.changed_at > course.arranged_at))))


def if_needed(course):
    """Catches notes from before this existed, and jobs lost to a restart or an empty quota."""
    now = timezone.now()
    if not _wants(course) or busy(course) or (course.changed_at and now - course.changed_at < timedelta(minutes=1)):
        return
    if not course.arranged_at:
        by_name(course)
        course.arranged_at = now
        Course.objects.filter(pk=course.pk).update(arranged_at=now)
    if ai.enabled() and (not course.arrange_tried or now - course.arrange_tried > RETRY) and course.materials.count() > 1:
        _soon(course.pk, course.changed_at, 0)


def by_hand(course):
    """The "Arrange again" button. Returns (worked, message)."""
    if not course.auto_order:
        return False, "An admin set this order by hand."
    if not ai.enabled():
        by_name(course)
        return True, "Sorted by name."
    if busy(course) or (course.arrange_tried and timezone.now() - course.arrange_tried < AGAIN):
        return False, "I just did that. Give me ten minutes, I have other courses."
    _soon(course.pk, course.changed_at, 0)
    return True, "Okay. Reading everything now. It takes up to a minute, then the page updates by itself."


def busy(course):
    return bool(course.arranging_since and timezone.now() - course.arranging_since < STUCK)


def _soon(pk, stamp, delay):
    def work():
        try:
            time.sleep(delay)
            if Course.objects.filter(pk=pk, changed_at=stamp).exists():  # else a newer upload has its own turn
                run(pk)
        except Exception:
            log.exception("Arranging failed")
        finally:
            connection.close()
    transaction.on_commit(lambda: threading.Thread(target=work, daemon=True, name=notify.BESIDE).start())


# ---------- the AI part ----------
def _describe(materials):
    parts, room = [], pages.SEND_LIMIT
    for i, m in enumerate(materials, 1):
        if m.gist is None:
            try:
                m.gist = pages.first_words(m)
            except Exception:
                log.warning("Couldn't read the start of material %s", m.pk)
                m.gist = ""
            Material.objects.filter(pk=m.pk).update(gist=m.gist)
        text = f'File {i}: "{m.title}" ({m.get_kind_display()})\n'
        short = 1100 if len(materials) <= 60 else 500
        if len(m.gist) > 60:
            parts.append({"text": text + f"It starts: {m.gist[:short]}\n"})
            continue
        try:  # a scan or photo: let it look at the first page
            look = pages.page_parts(m, 1, 1)
            size = sum(len(str(p)) for p in look)
            if size > min(room, 3_000_000):
                raise ValueError("too big")
            room -= size
            parts += [{"text": text + "Its first page:"}, *look]
        except Exception:
            parts.append({"text": text + "Nothing readable inside.\n"})
    return parts


def run(pk):
    now = timezone.now()
    free = Q(arranging_since=None) | Q(arranging_since__lt=now - STUCK)
    if not Course.objects.filter(free, pk=pk, auto_order=True).update(arranging_since=now, arrange_tried=now):
        return False
    course = Course.objects.get(pk=pk)
    listeners = list(course.students.values_list("pk", flat=True))
    notify.send(listeners, t="refresh")
    done = False
    try:
        materials = sorted(course.materials.exclude(review="held").select_related("course"), key=name_key)
        head, tail = materials[:MOST], materials[MOST:]
        if len(head) > 1:
            rows = ai.reading_order(_describe(head), str(course))
            seen, topics = [], {}
            for n, topic in rows:
                if 1 <= n <= len(head) and head[n - 1] not in seen:
                    seen.append(head[n - 1])
                    topics[head[n - 1].pk] = topic
            if len(seen) < len(head) * 0.7:
                raise ai.AIError("failed")
            missed = [m for m in head if m not in seen]
            final = sorted([*seen, *missed, *tail], key=lambda m: LAST.get(m.kind, 0))  # keeps the AI's order inside each group
            if Course.objects.filter(pk=pk, auto_order=True).exists():
                _store([m for m in final if Material.objects.filter(pk=m.pk).exists()], topics)
                done = True
    except ai.AIError as e:
        log.warning("Couldn't arrange %s: %s", course, e.kind)
    finally:
        fields = {"arranged_at": now, "arranged_ai": True} if done else {}
        Course.objects.filter(pk=pk).update(arranging_since=None, **fields)
        notify.send(listeners, t="refresh")
    return done
