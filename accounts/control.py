"""The control room: everything only the admin can see and do. Anyone else gets "page not found"."""
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, Min, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from live import notify
from study import ai, review, services
from study.models import DayLog, Material, Question

from . import owner
from .models import Notice, Site, User

NOT_STUDY = "\"{title}\" was removed because it isn't study material. Please only post notes, papers and other things for class."
QUIET_DAYS = 7


def admin_only(view):
    @wraps(view)
    @login_required
    def inner(request, *a, **k):
        if not request.user.is_staff:
            raise Http404
        return view(request, *a, **k)
    return inner


def _back(request, *fallback):
    n = request.POST.get("next", "")
    return redirect(n) if url_has_allowed_host_and_scheme(n, {request.get_host()}, request.is_secure()) else redirect(*fallback)


def _page(request, **ctx):
    return {**ctx, "queue": review.queue().count(), "first_password": owner.first_password(request.user)}


def _ago(days):
    return timezone.localdate() - timedelta(days=days)


# ---------- who really uses it ----------
def with_use(users=None):
    """Adds what each student did. A day counts when they opened the app; days covered by a sick note don't."""
    came = Q(logs__excused=False)
    week = Q(logs__date__gt=_ago(7))
    return (users or User.objects).annotate(
        days=Count("logs", filter=came), first_day=Min("logs__date", filter=came), last_day=Max("logs__date", filter=came),
        studied=Sum("logs__seconds", default=0), week=Sum("logs__seconds", filter=week, default=0))


def groups():
    """{key: (label, filter)}. Every filter works on with_use()."""
    now = timezone.now()
    return {
        "all": ("Everyone", Q()),
        "active": ("Here this week", Q(last_day__gt=_ago(7))),
        "studying": ("Studied this week", Q(week__gte=60)),
        "quiet": (f"Quiet for {QUIET_DAYS}+ days", Q(days__gt=1, last_day__lte=_ago(QUIET_DAYS))),
        "once": ("Came once, never back", Q(days__lte=1) & (Q(last_day__lte=_ago(2)) | Q(last_day=None, date_joined__lt=now - timedelta(days=2)))),
        "new": ("New this week", Q(date_joined__gt=now - timedelta(days=7))),
        "banned": ("Banned", ~Q(ban="") & (Q(ban_until=None) | Q(ban_until__gt=now))),
    }


@admin_only
def overview(request):
    review.if_needed()
    use, today = with_use(), timezone.localdate()
    counts = {k: (label, use.filter(q).count()) for k, (label, q) in groups().items()}
    rows = {r["date"]: r for r in DayLog.objects.filter(date__gt=_ago(14), excused=False).order_by().values("date").annotate(
        n=Count("pk"), hard=Count("pk", filter=Q(seconds__gte=60)))}
    days = [{"date": d, "n": rows.get(d, {}).get("n", 0), "hard": rows.get(d, {}).get("hard", 0)} for d in (_ago(i) for i in range(13, -1, -1))]
    most = max((d["n"] for d in days), default=0) or 1
    for d in days:
        d["h"] = round(76 * d["n"] / most)  # pixels
    log = DayLog.objects.filter(date=today).aggregate(s=Sum("seconds", default=0))
    return render(request, "accounts/control/overview.html", _page(
        request, counts=counts, days=days, minutes=log["s"] // 60, site=Site.now(),
        here=User.objects.filter(here_until__gt=timezone.now()).count(), today=days[-1],
        posts=Material.objects.count(), fresh=Material.objects.filter(created__gt=timezone.now() - timedelta(days=7)).count()))


SORTS = {"recent": ("Last here", ("-last_day", "-last_seen_at")), "week": ("Hours this week", ("-week",)), "total": ("Hours in all", ("-studied",)),
         "days": ("Days used", ("-days",)), "joined": ("Newest", ("-date_joined",)), "name": ("Name", ("display_name",))}


@admin_only
def students(request):
    every = groups()
    g, sort, q = request.GET.get("group", "all"), request.GET.get("sort", "recent"), " ".join(request.GET.get("q", "").split())
    g, sort = g if g in every else "all", sort if sort in SORTS else "recent"
    rows = with_use().filter(every[g][1])
    if q:
        rows = rows.filter(Q(display_name__icontains=q) | Q(username__icontains=q))
    if sort == "recent":  # people who never opened a page have no last day, and databases disagree on where those go
        rows = rows.order_by(F("last_day").desc(nulls_last=True), F("last_seen_at").desc(nulls_last=True), "pk")
    else:
        rows = rows.order_by(*SORTS[sort][1], "pk")
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    posted = dict(Material.objects.filter(uploader__in=[u.pk for u in page]).order_by().values_list("uploader").annotate(Count("pk")))
    warned = dict(Notice.objects.filter(user__in=[u.pk for u in page], kind="warn").order_by().values_list("user").annotate(Count("pk")))
    for u in page:
        u.posted, u.warned = posted.get(u.pk, 0), warned.get(u.pk, 0)
    return render(request, "accounts/control/students.html", _page(
        request, page=page, group=g, sort=sort, q=q, groups=[(k, v[0]) for k, v in every.items()], sorts=[(k, v[0]) for k, v in SORTS.items()]))


@admin_only
def student(request, pk):
    p = get_object_or_404(with_use(), pk=pk)
    if request.method == "POST":
        _discipline(request, p)
        return redirect("control_student", pk)
    return render(request, "accounts/control/student.html", _page(
        request, p=p, heat=services.heatmap(p), stats=services.lifetime(p), logs=p.logs.filter(date__gt=_ago(14)),
        reading=p.reading.select_related("material__course")[:12], posts=p.materials.with_counts().order_by("-created")[:20],
        notices=p.notices.all()[:20], courses=p.courses.all(), rooms=p.rooms.all(), asks=p.asks.count(), checks=p.checkpoints.filter(passed=True).count()))


def warn(by, to, text, kind="warn"):
    Notice.objects.create(user=to, by=by, kind=kind, text=text[:500])
    title = {"warn": "⚠️ Warning from the admin", "ban": "⛔ About your account"}.get(kind, "📌 A note from the admin")
    notify.tell([to], title=title, body=text[:180], url="/home/")


def ban(by, to, kind, days, why):
    to.ban, to.ban_why = kind, why[:300]
    to.ban_until = timezone.now() + timedelta(days=days) if days else None
    to.save(update_fields=["ban", "ban_until", "ban_why"])
    if kind == "post":
        warn(by, to, f"You can't post {to.ban_ends}. {why} Reading, streaks and rooms still work.", "ban")


def _discipline(request, p):
    do, text = request.POST.get("do"), " ".join(request.POST.get("text", "").split())
    if p.is_staff:
        return messages.error(request, "Admins can't be warned or banned here.")
    if do == "warn":
        if not text:
            return messages.error(request, "Write what the warning is about.")
        warn(request.user, p, text)
        messages.success(request, f"Warning sent to {p.first}. They have to press \"I understand\".")
    elif do == "ban":
        kind = "all" if request.POST.get("kind") == "all" else "post"
        days = request.POST.get("days", "")
        days = int(days) if days in ("1", "3", "7", "30") else 0
        ban(request.user, p, kind, days, text)
        messages.success(request, f"{p.first} {'is locked out' if kind == 'all' else 'can’t post'} {p.ban_ends}.")
    elif do == "unban":
        p.ban, p.ban_until, p.ban_why = "", None, ""
        p.save(update_fields=["ban", "ban_until", "ban_why"])
        notify.tell([p], title="You're back", body="The admin lifted your ban. Behave.", url="/home/")
        messages.success(request, f"{p.first} is free again.")
    elif do == "pin":
        User.objects.filter(pk=p.pk).update(pin="", pin_fails=0, pin_locked_until=None)
        messages.success(request, "PIN removed. They get in with their name and reg number, then can set a new one.")


# ---------- posts ----------
@admin_only
def posts(request):
    review.if_needed()
    tab = request.GET.get("tab", "queue")
    everything = Material.objects.select_related("course", "uploader").annotate(n_reports=Count("reports", distinct=True)).order_by("-created")
    rows = {"unsure": everything.filter(review="unsure"), "all": everything}.get(tab)
    if rows is None:
        tab, rows = "queue", everything.filter(pk__in=review.queue().values("pk"))
    q = request.GET.get("q", "").strip()
    if q:
        rows = rows.filter(Q(title__icontains=q) | Q(uploader__display_name__icontains=q) | Q(uploader__username__icontains=q) | Q(course__code__icontains=q))
    return render(request, "accounts/control/posts.html", _page(
        request, tab=tab, q=q, page=Paginator(rows, 30).get_page(request.GET.get("page")), ai_on=ai.enabled(),
        n_unsure=Material.objects.filter(review="unsure").count(), n_checking=Material.objects.filter(review="checking").count(),
        n_unread=Material.objects.filter(review="", hidden=False).count(),
        questions=Question.objects.filter(flags__isnull=False).select_related("course", "author").distinct()[:30] if tab == "queue" else []))


@admin_only
@require_POST
def post(request, pk):
    m = get_object_or_404(Material.objects.select_related("uploader", "course"), pk=pk)
    do, who, title = request.POST.get("do"), m.uploader, m.title
    text = " ".join(request.POST.get("text", "").split())
    if do == "approve":
        was = m.hidden
        review.approve(m)
        if was and who and not who.is_staff:
            notify.tell([who], title="Your post is up", body=f"The admin let \"{title}\" through.", url=f"/read/{m.pk}/")
        messages.success(request, f"\"{title}\" is on the {m.course.code} shelf.")
    elif do == "hold":
        review.take_down(m, "You took it down.")
        messages.success(request, f"\"{title}\" is hidden. Find it under Posts to delete it or let it back.")
        return redirect("control_posts")
    elif do in ("delete", "warn", "ban"):
        review.delete(m)
        said = f"\"{title}\" deleted."
        if who and not who.is_staff:
            why = text or NOT_STUDY.format(title=title)
            if do == "ban":
                days = request.POST.get("days", "")
                ban(request.user, who, "post", int(days) if days in ("1", "3", "7", "30") else 0, why)
                said += f" {who.first} can't post {who.ban_ends}."
            else:
                warn(request.user, who, why, "warn" if do == "warn" else "info")
                said += f" {who.first} got a {'warning' if do == 'warn' else 'note'}."
        messages.success(request, said)
        return redirect("control_posts")
    return _back(request, "control_posts")


@admin_only
@require_POST
def question(request, pk):
    q = get_object_or_404(Question, pk=pk)
    if request.POST.get("do") == "delete":
        q.delete()
        messages.success(request, "Question deleted.")
    else:
        q.flags.clear()
        Question.objects.filter(pk=pk).update(hidden=False)
        messages.success(request, "Question kept.")
    return redirect("control_posts")


# ---------- the site ----------
@admin_only
def settings_page(request):
    site, u = Site.now(), request.user
    form = PasswordChangeForm(u)
    if request.method == "POST" and request.POST.get("do") == "password":
        form = PasswordChangeForm(u, request.POST)
        if form.is_valid():
            form.save()
            update_session_auth_hash(request, u)  # stay in here; every other device is logged out
            messages.success(request, "Password changed. Other devices have to log in again.")
            from .views import remember_device
            return remember_device(request, redirect("control_settings"), u)
    elif request.method == "POST":
        for k in ("signups", "posting", "hold_all"):
            setattr(site, k, request.POST.get(k) == "1")
        site.save()
        messages.success(request, "Saved.")
        return redirect("control_settings")
    return render(request, "accounts/control/settings.html", _page(request, site=site, form=form, ai_on=ai.enabled()))


@admin_only
@require_POST
def announce(request):
    text, site = " ".join(request.POST.get("text", "").split())[:300], Site.now()
    site.banner = text
    site.save(update_fields=["banner"])
    if text and request.POST.get("push") == "1":
        everyone = User.objects.filter(onboarded=True, is_active=True).exclude(pk=request.user.pk).exclude(ban="all")
        notify.tell(everyone, title="📢 From the admin", body=text, url="/home/")
    messages.success(request, "It's on everyone's front page." if text else "Announcement removed.")
    return redirect("control")


@login_required
@require_POST
def notice_seen(request, pk):
    request.user.notices.filter(pk=pk, seen=None).update(seen=timezone.now())
    return _back(request, "home")
