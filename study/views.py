import json
import logging
import random
from datetime import timedelta
from pathlib import Path

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.handlers.asgi import ASGIRequest
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import FileResponse, Http404, HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Site
from live import notify
from rooms.models import Challenge, Room

from . import ai, arrange, checkpoints, game, goto, pages, review, services
from .convert import OFFICE, VERSION, ConversionError, to_pdf
from .forms import CourseFields, ExamForm, QuestionForm, UploadForm, fingerprint
from .models import Checkpoint, Course, Exam, Material, MaterialFile, MaterialProgress, Question, clean_code
from .remarks import POSTED, READER, remark, say

log = logging.getLogger(__name__)


def celebrate(request, events):
    """Queue pop-ups for the next page that loads."""
    if events:
        request.session["events"] = request.session.get("events", []) + events


def flash_errors(request, form):
    for errs in form.errors.values():
        for e in errs:
            messages.error(request, e)


def int_or(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@login_required
def home(request):
    u = request.user
    log = services.today_log(u)
    today = timezone.localdate()
    exams = list(u.exams.filter(date__gte=today).select_related("course")[:6])
    for e in exams:
        e.days = (e.date - today).days
    nudges = list(u.nudges_in.filter(seen=False).select_related("sender")[:5])
    u.nudges_in.filter(pk__in=[n.pk for n in nudges]).update(seen=True)
    visible = Material.objects.on_shelf(u)
    review.if_needed()
    resume = u.reading.filter(done=False, material__in=visible).select_related("material__course").first()
    if not resume:
        fresh = visible.filter(course__in=u.courses.all()).exclude(progress__user=u, progress__done=True)
        nxt = fresh.select_related("course").first()
        resume = MaterialProgress(user=u, material=nxt) if nxt else None
    return render(request, "study/home.html", {
        "log": log, "remark": remark(request.session, u, log, exams[0] if exams else None), "resume": resume,
        "quests": services.quests_for(u, log), "exams": exams, "exam_form": ExamForm(u), "nudges": nudges,
        "courses": _with_progress(u, u.courses.all()), "rooms": Room.objects.filter(pk__in=u.rooms.all()).annotate(n=Count("members")).order_by("-created"),
        "challenges": Challenge.objects.filter(room__members=u, settled=False, ends__gt=timezone.now()).exclude(
            entries__in=u.challenge_entries.filter(finished__isnull=False)).select_related("room", "creator").distinct()[:4],
        "banner": Site.now().banner, "queue": review.queue().count() if u.is_staff else 0,
        "week": services.heatmap(u, 1)[0], "tomorrow_goal": u.goal_minutes if u.goal_minutes != log.goal_minutes else None,
    })


def _with_progress(u, courses):
    courses = list(courses.annotate(total=Count("materials", filter=Q(materials__hidden=False))).order_by("code"))
    done = dict(u.reading.filter(done=True, material__hidden=False).order_by()
                .values_list("material__course").annotate(Count("pk")))
    for c in courses:
        c.done = done.get(c.pk, 0)
        c.percent = 100 * c.done // c.total if c.total else 0
    return courses


# ---------- units ----------
@login_required
def units(request):
    u = request.user
    form = CourseFields(request.POST or None)
    if request.method == "POST" and (why := posting_block(u)) and not Course.objects.filter(code=clean_code(request.POST.get("code"))).exists():
        messages.error(request, why)  # joining a course is fine, opening a new shelf counts as posting
        return redirect("units")
    if request.method == "POST" and form.is_valid():
        c, new = Course.shelf(form.cleaned_data["code"], form.cleaned_data["course_title"], u)
        u.courses.add(c)
        messages.success(request, f"{c.code} added. Be the first to post notes." if new else f"{c.code} was already here. You're in it now.")
        return redirect("unit", c.pk)
    q = request.GET.get("q", "").strip()
    others = Course.objects.exclude(students=u).annotate(n=Count("students")).order_by("code")
    if q:
        others = others.filter(Q(code__icontains=q) | Q(title__icontains=q))
    return render(request, "study/units.html", {
        "mine": _with_progress(u, u.courses.all()), "others": others[:60], "q": q, "form": form})


@login_required
@require_POST
def enrol(request, pk):
    c = get_object_or_404(Course, pk=pk)
    if request.user.courses.filter(pk=pk).exists():
        request.user.courses.remove(c)
        messages.success(request, f"Dropped {c.code}. We will not speak of it.")
        return redirect("units")
    request.user.courses.add(c)
    messages.success(request, f"{c.code} is on your list. No pressure. Some pressure.")
    return redirect("unit", pk)


@login_required
def unit(request, pk):
    c = get_object_or_404(Course, pk=pk)
    arrange.if_needed(c)
    review.if_needed()
    everything = c.materials.on_shelf(request.user)
    counts = dict(everything.order_by().values_list("kind").annotate(Count("pk")))
    kinds = [(v, label, counts[v]) for v, label in Material.Kind.choices if v in counts]
    kind = request.GET.get("kind", "")
    mats = everything.with_counts()
    if kind in counts:
        mats = mats.filter(kind=kind)
    mats = list(mats)
    prog = {p.material_id: p for p in request.user.reading.filter(material__course=c)}
    found_next = False
    for i, m in enumerate(mats):
        m.prog = prog.get(m.pk)
        m.is_next = not found_next and not (m.prog and m.prog.done)
        found_next = found_next or m.is_next
        m.shift = [0, 1, 2, 1, 0, -1, -2, -1][i % 8]
    return render(request, "study/unit.html", {
        "c": c, "arranging": arrange.busy(c), "mats": mats, "kinds": kinds, "kind": kind, "total": sum(counts.values()), "enrolled": request.user.courses.filter(pk=pk).exists(),
        "n_questions": c.questions.filter(hidden=False).count(), "classmates": c.students.count()})


@login_required
@require_POST
def arrange_now(request, pk):
    c = get_object_or_404(Course, pk=pk)
    say_, text = arrange.by_hand(c)
    (messages.success if say_ else messages.error)(request, text)
    return redirect("unit", pk)


# ---------- materials ----------
@login_required
def library(request):
    """No filters: one shelf per course. With a search: a flat list of matches."""
    u = request.user
    visible = Material.objects.on_shelf(u)
    q, kind = request.GET.get("q", "").strip(), request.GET.get("kind", "")
    kind = kind if kind in Material.Kind.values else ""
    ctx = {"q": q, "kind": kind, "kinds": Material.Kind.choices, "total": visible.count()}
    if q or kind:
        mats = visible.with_counts().order_by("-created")
        if q:
            mats = mats.filter(Q(title__icontains=q) | Q(course__code__icontains=q) | Q(course__code=clean_code(q))
                               | Q(course__title__icontains=q))
        if kind:
            mats = mats.filter(kind=kind)
        ctx["page"] = Paginator(mats, 40).get_page(request.GET.get("page"))
    else:
        live = Q(materials__hidden=False)
        ctx["shelves"] = Course.objects.annotate(
            n=Count("materials", filter=live), papers=Count("materials", filter=live & Q(materials__kind="paper")),
            latest=Max("materials__created", filter=live)).order_by("code")
        ctx["fresh"] = visible.with_counts().order_by("-created")[:8]
    return render(request, "study/library.html", ctx)


@login_required
def my_posts(request):
    mats = request.user.materials.with_counts().order_by("-created")
    return render(request, "study/my_posts.html", {"page": Paginator(mats, 40).get_page(request.GET.get("page"))})


def posting_block(user):
    """Why this student can't post right now, or nothing."""
    if user.is_staff:
        return ""
    if user.banned:
        return f"You can't post {user.ban_ends}. {('Reason: ' + user.ban_why) if user.ban_why else ''}".strip()
    return "" if Site.now().posting else "The admin has paused new posts for now. Reading and everything else still works."


def _file_away(user, course, d, titles, kinds, join, replace=False):
    """Turn uploaded files into materials. Returns titles in three lists: added, already there, refreshed."""
    groups, photos = [], None
    for i, f in enumerate(d["files"]):
        title = " ".join((titles[i] if i < len(titles) else "").split()) or Path(f.name).stem.replace("_", " ")
        kind = kinds[i] if i < len(kinds) and kinds[i] in Material.Kind.values else Material.Kind.NOTES
        if join and f.sniffed.startswith("image/"):
            if photos:
                photos["files"].append(f)
                continue
            photos = {"title": title, "kind": kind, "files": [f]}
            groups.append(photos)
        else:
            groups.append({"title": title, "kind": kind, "files": [f]})
    added, skipped, updated, state = [], [], [], review.state_for(user)
    for g in groups:
        for f in g["files"]:
            f.sha = fingerprint(f)
        known = MaterialFile.objects.filter(material__course=course, sha__in=[f.sha for f in g["files"]])
        if known.values("sha").distinct().count() == len({f.sha for f in g["files"]}):
            old = known.filter(converter__lt=VERSION).select_related("material")
            if g["files"][0].sniffed in OFFICE and old:
                # Same slides, but converted before the converter got better. Swap in a fresh PDF and keep
                # the title, thanks and everyone's reading place. A new row means phones don't show a cached copy.
                f = g["files"][0]
                for o in old:
                    f.seek(0)
                    with transaction.atomic():
                        MaterialFile.objects.create(material=o.material, file=to_pdf(f, f.sniffed), mime="application/pdf",
                                                    sha=f.sha, order=o.order, converter=VERSION)
                        stale = o.file.name
                        o.delete()
                    o.file.storage.delete(stale)
                    updated.append(o.material.title)
                continue
            skipped.append(g["title"])
            continue
        # Fingerprints are of the original file, so the same slides posted twice are caught before converting.
        ready = [(to_pdf(f, f.sniffed), "application/pdf", f.sha, VERSION) if f.sniffed in OFFICE else (f, f.sniffed, f.sha, 0)
                 for f in g["files"]]
        if replace and len(ready) == 1:
            # A better copy of something this student posted before: same shelf, same title, one file each.
            mine = course.materials.filter(uploader=user, title__iexact=g["title"][:140]).annotate(n=Count("files")).filter(n=1)
            old = mine.first() if mine.count() == 1 else None
            if old:
                f, mime, sha, version = ready[0]
                before = old.files.get()
                with transaction.atomic():
                    MaterialFile.objects.create(material=old, file=f, mime=mime, sha=sha, converter=version)
                    stale = before.file.name
                    before.delete()
                    Material.objects.filter(pk=old.pk).update(gist=None, **state)
                before.file.storage.delete(stale)
                updated.append(old.title)
                continue
        with transaction.atomic():
            m = Material.objects.create(course=course, title=g["title"][:140], kind=g["kind"], uploader=user, **state)
            for i, (f, mime, sha, version) in enumerate(ready):
                MaterialFile.objects.create(material=m, file=f, mime=mime, sha=sha, order=i, converter=version)
        added.append(m.title)
    return added, skipped, updated


@login_required
def upload(request):
    u = request.user
    wants_json = request.headers.get("Accept") == "application/json"
    here = Course.objects.filter(pk=int_or(request.GET.get("unit"), 0)).first()
    form = UploadForm(request.POST or None, request.FILES or None,
                      initial={"code": here.code, "course_title": here.title} if here else None)
    if request.method == "POST" and (why := posting_block(u)):
        if wants_json:
            return JsonResponse({"error": why}, status=403)
        messages.error(request, why)
        return redirect("upload")
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        course, new = Course.shelf(d["code"], d["course_title"], u)
        try:
            added, skipped, updated = _file_away(u, course, d, request.POST.getlist("titles"), request.POST.getlist("kinds"),
                                        request.POST.get("join") == "1", request.POST.get("replace") == "1")
        except Exception as e:
            if new and not course.materials.exists():
                course.delete()  # don't leave an empty shelf behind
            if isinstance(e, ConversionError):
                error, status = str(e), 422
            else:
                log.exception("Upload could not be stored")
                error, status = "The file store didn't answer. Try again in a minute.", 502
            if wants_json:
                return JsonResponse({"error": error}, status=status)
            messages.error(request, error)
            return redirect("upload")
        u.courses.add(course)
        if added or updated:
            arrange.changed(course)
        for _ in added:
            earns = services.today_log(u).uploads < game.UPLOAD_DAILY_XP_CAP
            celebrate(request, services.record(u, "uploads", game.XP_UPLOAD if earns else 0))
        url = reverse("unit", args=[course.pk])
        begins = review.state_for(u)["review"]
        if begins == "checking" and (added or updated):
            review.start()
        line = {"checking": "I'm having a quick look inside first. Classmates see it in about a minute.",
                "held": "The admin approves every post right now. It shows once that's done."}.get(begins) or random.choice(POSTED)
        if begins == "held" and added:
            review.tell_admins(f"{len(added)} new post{'s' if len(added) > 1 else ''} to approve", f"{u.first} posted to {course.code}.")
        if wants_json:
            return JsonResponse({"added": added, "skipped": skipped, "updated": updated, "url": url, "shelf": str(course), "say": line})
        if added:
            messages.success(request, f"{len(added)} posted to {course.code}. {line}")
        if updated:
            messages.success(request, f"Refreshed with a clearer copy: {', '.join(updated)}")
        if skipped:
            messages.error(request, f"Already on the shelf: {', '.join(skipped)}")
        return redirect(url)
    if request.method == "POST" and wants_json:
        return JsonResponse({"error": " ".join(e for errs in form.errors.values() for e in errs)}, status=400)
    return render(request, "study/upload.html", {
        "form": form, "blocked": posting_block(u), "max_mb": settings.MAX_UPLOAD_MB, "max_files": settings.MAX_FILES_PER_MATERIAL,
        "kinds": Material.Kind.choices, "codes": list(Course.objects.values("code", "title"))})


@login_required
def read(request, pk):
    m = get_object_or_404(Material.objects.visible_to(request.user).with_counts(), pk=pk)
    p, _ = MaterialProgress.objects.get_or_create(user=request.user, material=m)
    celebrate(request, services.record(request.user, "opened", item=m.pk))
    goto.ensure(m)
    return render(request, "study/read.html", {
        "m": m, "p": p, "files": m.files.all(), "lines": READER, "ai": ai.enabled(), "asks_left": checkpoints.asks_left(request.user),
        "checks": checkpoints.overview(request.user, m),
        "can_check": checkpoints.available(m),
        "thanked": m.thanks.filter(pk=request.user.pk).exists(),
        "beat": settings.BEAT_SECONDS, "idle": settings.IDLE_SECONDS, "every": settings.CHECK_EVERY})


async def _pieces(data):
    read, close = sync_to_async(data.read, thread_sensitive=False), sync_to_async(data.close, thread_sensitive=False)
    try:
        while chunk := await read(256 * 1024):
            yield chunk
    finally:
        await close()


@login_required
def material_file(request, pk):
    f = get_object_or_404(MaterialFile, pk=pk, material__in=Material.objects.visible_to(request.user))
    try:
        data = f.file.open("rb")
    except FileNotFoundError:
        raise Http404
    if isinstance(request, ASGIRequest):
        r = StreamingHttpResponse(_pieces(data), content_type=f.mime)
        r["Content-Length"] = data.size
    else:
        r = FileResponse(data, content_type=f.mime)
    r["Cache-Control"] = "private, max-age=2592000, immutable"  # files never change, so save data and egress
    return r


@login_required
@require_POST
def material_action(request, pk, action):
    u = request.user
    m = get_object_or_404(Material.objects.visible_to(u), pk=pk)
    if action == "thanks":
        if m.uploader_id == u.pk:
            messages.error(request, "Thanking yourself? Bold.")
        elif m.thanks.filter(pk=u.pk).exists():
            m.thanks.remove(u)
        else:
            m.thanks.add(u)
    elif action == "report":
        if not m.reports.exists():
            review.tell_admins("A post was reported", f"{m.title}, {m.course.code}")
        m.reports.add(u)
        if m.reports.count() >= settings.REPORTS_TO_HIDE:
            Material.objects.filter(pk=pk).update(hidden=True)
        messages.success(request, "Reported. An admin will look at it.")
        return redirect("unit", m.course_id)
    elif action == "done":
        p, _ = MaterialProgress.objects.get_or_create(user=u, material=m)
        p.done = not p.done
        first = p.done and not p.rewarded and p.seconds >= 120
        p.rewarded = p.rewarded or first
        p.save()
        if first:
            celebrate(request, services.record(u, None, game.XP_FINISH_MATERIAL))
        if p.done:
            messages.success(request, f"One down. {m.title} is history.")
            return redirect("unit", m.course_id)
    elif action == "delete" and (m.uploader_id == u.pk or u.is_staff):
        course = m.course_id
        review.delete(m)
        messages.success(request, "Deleted. You can post it again any time.")
        if request.POST.get("back") == "mine":
            return redirect("my_posts")
        return redirect("unit", course)
    return redirect("read", pk)


@login_required
@require_POST
def beat(request):
    mid = int_or(request.POST.get("material"))
    was = services.today_log(request.user)
    before = (was.seconds // 60, request.user.studying_now)
    out = services.beat(request.user, material=mid, start=request.POST.get("start") == "1", stop=request.POST.get("stop") == "1")
    gained = out.pop("gained")
    if (out["seconds"] // 60, request.POST.get("stop") != "1") != before:
        notify.person_changed(request.user)  # started, stopped, or a minute further
    if mid:
        try:
            seen = json.loads(request.POST.get("seen") or "{}")
        except ValueError:
            seen = {}
        out.update(checkpoints.track(request.user, mid, seen, int_or(request.POST.get("page"), 0), int_or(request.POST.get("pages"), 0), gained))
    return JsonResponse(out)


# ---------- checkpoints and the AI helper ----------
def _material(request, pk):
    return get_object_or_404(Material.objects.visible_to(request.user).select_related("course"), pk=pk)


def _range(m, block):
    ranges = pages.blocks(checkpoints.total_pages(m))
    if block >= len(ranges):
        raise Http404
    return ranges[block]


@login_required
@require_POST
def cook(request, pk, block):
    m = _material(request, pk)
    _range(m, block)
    return JsonResponse({"state": checkpoints.cook(m, block)})


@login_required
@require_POST
def checkpoint(request, pk, block):
    m = _material(request, pk)
    a, b = _range(m, block)
    state = checkpoints.cook(m, block)
    if state == "cooking":
        return JsonResponse({"state": state})
    state, c, qs = checkpoints.open_round(request.user, m, block, again=request.POST.get("again") == "1")
    if state != "ready":
        return JsonResponse({"state": state, "had": len(c.seen)})
    return JsonResponse({
        "state": "ready", "id": c.pk, "a": a, "b": b, "intro": say(request.session, "check_intro", name=request.user.first, a=a, b=b)["text"],
        "questions": [{"id": q.pk, "text": q.text, "ai": q.ai, "options": random.sample(q.options, len(q.options))} for q in qs]})


@login_required
@require_POST
def run_away(request, pk, block):
    m = _material(request, pk)
    a, b = _range(m, block)
    c, _ = Checkpoint.objects.get_or_create(user=request.user, material=m, block=block)
    c.ran = min(c.ran + 1, 999)
    c.save(update_fields=["ran"])
    return JsonResponse(say(request.session, "check_run_again" if c.ran > 1 else "check_run", name=request.user.first, ran=c.ran, a=a, b=b))


@login_required
def ask(request, pk):
    m, u = _material(request, pk), request.user
    if request.method != "POST":
        old = reversed(u.asks.filter(material=m)[:8])
        return JsonResponse({"log": [{"q": x.question, "a": x.answer, "page": x.page} for x in old], "left": checkpoints.asks_left(u)})
    q = " ".join(request.POST.get("q", "").split())[:600]
    page = int_or(request.POST.get("page"), 1)
    if not q:
        return HttpResponseBadRequest()
    if not checkpoints.asks_left(u):
        return JsonResponse({"error": say(request.session, "ask_none_left")["text"], "left": 0})
    recent = reversed(u.asks.filter(material=m, created__gte=timezone.now() - timedelta(hours=2))[:3])
    try:
        parts = pages.page_parts(m, page, page)
        others = pages.mentioned(q, checkpoints.total_pages(m), page)
        for n in others:
            parts += pages.page_parts(m, n, n)
        a = ai.help_with(parts, f"{m.course.code} {m.title}", page, q, [(x.question, x.answer) for x in recent], others)
    except ai.AIError as e:
        bucket = "ask_quota" if e.kind == "quota" else "ask_busy"
        return JsonResponse({"error": say(request.session, bucket)["text"], "left": checkpoints.asks_left(u)})
    except Exception:
        log.exception("Couldn't open the page for the AI helper")
        return JsonResponse({"error": "I can't open that page. Try the one next to it.", "left": checkpoints.asks_left(u)})
    u.asks.create(material=m, page=max(1, min(page, 5000)), question=q, answer=a)
    return JsonResponse({"answer": a, "left": checkpoints.asks_left(u)})


@login_required
def go_to(request, pk):
    """GET: instant guesses, or search results for ?q=. POST: ask the AI about this page."""
    m, u = _material(request, pk), request.user
    page = int_or(request.POST.get("page") or request.GET.get("page"), 1)
    ix = goto.ensure(m)
    if ix.state == "building":
        return JsonResponse({"state": "building"})
    if not ix.data.get("pages"):
        return JsonResponse({"state": "none"})
    others = goto._neighbours(m)
    if request.method == "GET" and request.GET.get("q"):
        return JsonResponse({"state": "ready", "hints": goto.search(m, ix.data, request.GET["q"][:80], others)})
    kept = goto.cached(m, page, ix.sig)
    if request.method == "POST" and kept is None:
        if not goto.left_today(u) or ix.state == "scan":
            return JsonResponse({"hints": []})
        try:
            kept = goto.with_ai(u, m, ix, page, others)
        except ai.AIError:
            return JsonResponse({"hints": []})
        except Exception:
            log.exception("Couldn't suggest pages")
            return JsonResponse({"hints": []})
    if request.method == "POST":
        return JsonResponse({"hints": kept})
    quick = goto.instant(m, ix.data, page, others)
    better = {(h["mid"], h["page"]): h for h in kept or [] if h["why"]}  # the AI's reason says more than "mentions Table A-6"
    sure = [{**better.get((h["mid"], h["page"]), h), "exact": True} for h in quick if h["exact"]]
    return JsonResponse({
        "state": "ready", "shift": ix.data.get("shift", 0), "hints": goto.merge(sure, kept or [], quick),
        "ask": kept is None and ai.enabled() and ix.state == "ready" and len(sure) < 3 and goto.left_today(u) > 0})


@login_required
@require_POST
def flag_question(request, pk):
    """Two students saying a question is wrong hides it until an admin looks."""
    q = get_object_or_404(Question, pk=pk)
    q.flags.add(request.user)
    if q.flags.count() >= 2 or q.author_id == request.user.pk:
        Question.objects.filter(pk=pk).update(hidden=True)
    return JsonResponse({"ok": True})


# ---------- quiz ----------
@login_required
def quiz(request, pk):
    c = get_object_or_404(Course, pk=pk)
    ids = list(c.questions.filter(hidden=False).values_list("pk", flat=True))
    had = {k: n for n, k in enumerate(request.session.get(f"quiz{pk}", []))}
    random.shuffle(ids)
    ids = sorted(ids, key=lambda k: had.get(k, -1))[:5]  # ones they haven't had, then the ones from longest ago
    request.session[f"quiz{pk}"] = [*(k for k in had if k not in ids), *ids][-300:]
    qs = list(Question.objects.filter(pk__in=ids))
    random.shuffle(qs)
    for q in qs:
        q.shuffled = random.sample(q.options, len(q.options))
    return render(request, "study/quiz.html", {"c": c, "qs": qs, "beat": settings.BEAT_SECONDS,
                                               "idle": settings.IDLE_SECONDS, "lines": READER})


@login_required
@require_POST
def answer(request, pk):
    q = get_object_or_404(Question, pk=pk)
    pick = request.POST.get("pick")
    if pick not in dict(q.options):
        return HttpResponseBadRequest()
    ok, ev = pick == q.correct, []
    if ok:
        earns = services.today_log(request.user).quiz_correct < game.QUIZ_DAILY_XP_CAP
        ev = services.record(request.user, "quiz_correct", game.XP_QUIZ if earns else 0)
    out = {"ok": ok, "correct": q.correct, "why": q.why, "events": ev}
    if cid := int_or(request.POST.get("checkpoint")):
        r, more = checkpoints.mark(request.user, cid, q, ok)
        if r:
            c = Checkpoint.objects.select_related("material").get(pk=cid)
            a, b = _range(c.material, c.block)
            bucket = "check_perfect" if r["score"] == r["total"] else "check_pass" if r["passed"] else "check_fail"
            line = say(request.session, bucket, name=request.user.first, a=a, b=b, score=r["score"], total=r["total"])
            out["result"] = {**r, **line, "a": a, "b": b, "block": c.block}
            out["events"] = ev + more
    return JsonResponse(out)


@login_required
def add_question(request, pk):
    c = get_object_or_404(Course, pk=pk)
    form = QuestionForm(request.POST or None)
    if why := posting_block(request.user):
        messages.error(request, why)
        return redirect("unit", pk)
    if request.method == "POST" and form.is_valid():
        q = form.save(commit=False)
        q.course, q.author = c, request.user
        q.save()
        messages.success(request, "Question added. Somebody is going to get that wrong because of you.")
        return redirect("unit", pk)
    return render(request, "study/add_question.html", {"c": c, "form": form})


# ---------- exams ----------
@login_required
@require_POST
def add_exam(request):
    form = ExamForm(request.user, request.POST)
    if form.is_valid():
        e = form.save(commit=False)
        e.user = request.user
        e.save()
        messages.success(request, "On the calendar. The countdown has begun.")
    else:
        flash_errors(request, form)
    return redirect("home")


@login_required
@require_POST
def delete_exam(request, pk):
    get_object_or_404(Exam, pk=pk, user=request.user).delete()
    return redirect("home")
