"""
Keeps non-study files off the shelves.

A new post stays invisible to classmates until the AI has looked inside it, usually within a minute. Study material then
appears by itself. Anything else is held for the admin. If the AI can't answer (no key, free quota used up), posts go
through and are looked at later, so a bad day at Google doesn't stop the class from sharing.
"""
import logging
import threading
import time
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import Site, User
from live import notify

from . import ai, pages
from .models import Material

log = logging.getLogger(__name__)
BATCH = 8                       # files in one request
QUIET = 3                       # seconds, so several files posted together share a request
LOST = timedelta(minutes=4)     # a check that never finished, for example because the server restarted
RETRY = timedelta(minutes=30)   # after the AI couldn't answer
HOLD_NOTE = "You asked to approve every post."
_swept = 0.0


def state_for(user):
    """How a fresh post by this student starts out, as Material fields."""
    if user.is_staff:
        return {"review": "approved", "hidden": False, "review_note": "", "review_at": None}
    if Site.now().hold_all:
        return {"review": "held", "hidden": True, "review_note": HOLD_NOTE, "review_at": None}
    if ai.enabled():
        return {"review": "checking", "hidden": True, "review_note": "", "review_at": None}
    return {"review": "", "review_note": "", "review_at": None}


def _waiting():
    now = timezone.now()
    return Material.objects.filter(
        Q(review="checking") & (Q(review_at=None) | Q(review_at__lt=now - LOST))
        | Q(review="", hidden=False) & (Q(review_at=None) | Q(review_at__lt=now - RETRY)))


def start(delay=QUIET):
    """Look at everything that is waiting, beside the request."""
    def work():
        try:
            time.sleep(delay)
            run()
        except Exception:
            log.exception("Checking posts failed")
        finally:
            connection.close()
    transaction.on_commit(lambda: notify._beside(work))


def if_needed():
    """Older posts from before this existed, and checks lost to a restart or an empty quota. Cheap to call often."""
    global _swept
    if time.monotonic() - _swept < 60 and _swept:
        return
    _swept = time.monotonic()
    if (ai.enabled() and _waiting().exists()) or Material.objects.filter(review="checking", created__lt=timezone.now() - LOST).exists():
        start(0)


_one = threading.Lock()


def run():
    with _one:
        while mine := _claim():
            if not _check(mine):  # the AI is out: don't keep the rest waiting, look at them later
                _waiting().filter(review="checking").update(review="", hidden=False, review_at=timezone.now())
                break


def _claim():
    """New posts first. Marking them keeps a second worker away."""
    now, mine = timezone.now(), []
    for m in _waiting().select_related("course", "uploader").order_by(F("review").desc(), "created")[:BATCH]:
        if _waiting().filter(pk=m.pk).update(review_at=now):
            mine.append(m)
    return mine


def _describe(m, i, room):
    head = f'File {i}: posted as "{m.title}" under {m.course}\n'
    try:
        text = pages.sample(m)
        if len(text) > 120:
            return [{"text": head + text + "\n"}], 0
        look = pages.page_parts(m, 1, 1)
        size = sum(len(str(p)) for p in look)
        if size <= room:
            return [{"text": head + "Its first page:"}, *look], size
    except Exception:
        log.warning("Couldn't look inside material %s", m.pk)
    return [{"text": head + "Nothing readable inside.\n"}], 0


def _check(mine):
    """Returns False when the AI is out, so the caller stops."""
    said, room = None, pages.SEND_LIMIT
    if ai.enabled():
        parts = []
        for i, m in enumerate(mine, 1):
            more, size = _describe(m, i, room)
            parts += more
            room -= size
        for go in range(2):
            try:
                said = ai.judge(parts)
                break
            except ai.AIError as e:
                log.warning("Posts not checked: %s", e.kind)
                if e.kind in ("off", "quota") or go:
                    break
                time.sleep(8)
    held = 0
    for i, m in enumerate(mine, 1):
        verdict, reason = (said or {}).get(i, ("", ""))
        held += settle(m, verdict, reason)
    if held:
        tell_admins(f"{held} post{'s' if held > 1 else ''} held for you", "The AI doesn't think it belongs on a study site." if held == 1 else "The AI doesn't think they belong on a study site.")
    listeners = set(User.objects.filter(courses__in={m.course_id for m in mine}).values_list("pk", flat=True))
    notify.send(listeners, t="refresh")
    return said is not None


def settle(m, verdict, reason):
    """Write down a verdict, unless the admin decided meanwhile. Returns True if the post is now held."""
    row, now = Material.objects.filter(pk=m.pk, review=m.review), timezone.now()
    if verdict == "no":
        if not row.update(review="held", hidden=True, review_note=reason, review_at=now):
            return False
        if m.uploader:
            notify.tell([m.uploader], title="A post is waiting for the admin", url="/library/mine/",
                        body=f"\"{m.title}\" doesn't look like study material. If it is, the admin will let it through.")
        return True
    # Only a post that was hidden for this check comes out. One hidden by reports stays hidden.
    show = {"hidden": False} if m.review == "checking" and m.reports.count() < settings.REPORTS_TO_HIDE else {}
    row.update(review={"study": "ok", "unsure": "unsure"}.get(verdict, ""), review_note=reason if verdict == "unsure" else "", review_at=now, **show)
    return False


# ---------- the admin's side ----------
def tell_admins(title, body):
    notify.tell(User.objects.filter(is_staff=True, is_active=True), title=title, body=body, url="/control/posts/")


def queue():
    """Posts that need the admin: held, hidden after reports, or reported."""
    return Material.objects.filter(Q(review="held") | Q(hidden=True) & ~Q(review="checking") | Q(reports__isnull=False)).distinct()


def approve(m):
    m.reports.clear()
    Material.objects.filter(pk=m.pk).update(review="approved", hidden=False, review_note="", review_at=timezone.now())


def take_down(m, note):
    Material.objects.filter(pk=m.pk).update(review="held", hidden=True, review_note=note[:200], review_at=timezone.now())


def delete(m):
    """The row first, then the files, so a failed delete can't leave a post without its file."""
    files = [(f.file.storage, f.file.name) for f in m.files.all()]
    m.delete()
    for storage, name in files:
        try:
            storage.delete(name)
        except Exception:
            log.exception("Left a file behind: %s", name)
