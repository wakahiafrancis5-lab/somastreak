from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from live import notify
from study import services
from study.game import BADGES, PEEK_PRICE, SHOP
from study.models import Course
from study.remarks import peek_remark, say

from . import owner
from .forms import JoinForm, PinForm, ProfileForm, WelcomeForm
from .models import COLORS, Site, User


def _safe_next(request):
    n = request.POST.get("next") or request.GET.get("next") or ""
    return n if url_has_allowed_host_and_scheme(n, {request.get_host()}, request.is_secure()) else ""


KNOWN = "adminhere"  # on devices where an admin has logged in before


def _known(request, user):
    return request.get_signed_cookie(KNOWN, default="", salt=user.password) == str(user.pk)


def remember_device(request, response, user):
    response.set_signed_cookie(KNOWN, str(user.pk), salt=user.password, max_age=60 * 60 * 24 * 365,
                               httponly=True, samesite="Lax", secure=request.is_secure())
    return response


def _staff_join(request, form, user):
    """Admins need a password. Strangers can lock out strangers, but never a device the admin has used."""
    password, now = form.cleaned_data["password"], timezone.now()
    if not password:
        form.add_error("password", "This account is secured with a password. Enter it to get in.")
        return None
    known = _known(request, user)
    if not known and user.pin_locked_until and user.pin_locked_until > now:
        form.add_error("password", "Too many wrong tries. Try again in 10 minutes.")
        return None
    if user.is_active and user.check_password(password):
        user.pin_fails, user.pin_locked_until = 0, None
        user.save(update_fields=["pin_fails", "pin_locked_until"])
        return user
    if not known:
        user.pin_fails += 1
        if user.pin_fails >= 6:
            user.pin_fails, user.pin_locked_until = 0, now + timedelta(minutes=10)
        user.save(update_fields=["pin_fails", "pin_locked_until"])
    form.add_error("password", "Wrong password.")
    return None


def _try_join(request, form):
    """Find or create the student. Returns None and adds a form error when they can't come in."""
    d = form.cleaned_data
    if owner.is_owner_reg(d["reg"]):
        owner.ensure()
    with transaction.atomic():
        user = User.objects.select_for_update().filter(username=d["reg"]).first()
        if user is None:
            if not Site.now().signups:
                form.add_error(None, "New accounts are closed for now. If you already have one, check your reg number.")
                return None
            user = User(username=d["reg"], display_name=d["name"])
            user.set_unusable_password()
            try:
                with transaction.atomic():
                    user.save()
            except IntegrityError:
                form.add_error(None, "That was a double tap. Try once more.")
                return None
            return user
        if user.is_staff:
            return _staff_join(request, form, user)
        if not user.is_active:
            form.add_error(None, "This account is closed.")
            return None
        now = timezone.now()
        if user.pin_locked_until and user.pin_locked_until > now:
            form.add_error(None, "Too many wrong tries. Breathe, revise something, try again in 10 minutes.")
            return None
        name_ok = user.display_name.casefold() == d["name"].casefold()
        pin_ok = not user.pin or user.check_pin(d["pin"])
        if name_ok and pin_ok:
            user.pin_fails, user.pin_locked_until = 0, None
            user.save(update_fields=["pin_fails", "pin_locked_until"])
            return user
        user.pin_fails += 1
        if user.pin_fails >= 6:
            user.pin_fails, user.pin_locked_until = 0, now + timedelta(minutes=10)
        user.save(update_fields=["pin_fails", "pin_locked_until"])
        if not name_ok:
            form.add_error("name", "This reg number is registered under a different name. Type it the way you did the first time.")
        else:
            form.add_error("pin", "This account has a PIN. Enter it to get in." if not d["pin"] else "Wrong PIN.")
        return None


def join(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = JoinForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = _try_join(request, form)
        if user:
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            r = redirect(_safe_next(request) or "home")
            return remember_device(request, r, user) if user.is_staff else r
    return render(request, "accounts/join.html", {
        "form": form, "next": _safe_next(request),
        "show_pin": form.is_bound and "pin" in form.errors, "show_password": form.is_bound and "password" in form.errors,
    })


@login_required
def welcome(request):
    u = request.user
    form = WelcomeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        u.goal_minutes, u.onboarded = d["goal"], True
        u.save(update_fields=["goal_minutes", "onboarded"])
        u.courses.set(Course.objects.filter(pk__in=[x for x in request.POST.getlist("courses") if x.isdigit()]))
        log = services.today_log(u)
        if not log.completed_at:
            log.goal_minutes = u.goal_minutes
            log.save(update_fields=["goal_minutes"])
        messages.success(request, f"You're in, {u.first}. The degree is that way. Start walking.")
        return redirect(request.session.pop("after_welcome", None) or "home")
    return render(request, "accounts/welcome.html", {"form": form, "courses": Course.objects.all()})


@login_required
def profile(request):
    u = request.user
    form = ProfileForm(request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            d = form.cleaned_data
            u.display_name, u.color = d["name"], d["color"]
            note = services.change_goal(u, d["goal"])
            u.save(update_fields=["display_name", "color", "goal_minutes"])
            messages.success(request, note or "Saved.")
            return redirect("profile")
        for errs in form.errors.values():
            for e in errs:
                messages.error(request, e)
    have = set(u.badges.values_list("key", flat=True))
    return render(request, "accounts/profile.html", {
        "colors": COLORS, "heat": services.heatmap(u), "next": _safe_next(request),
        "badges": [{**b, "have": b["key"] in have} for b in BADGES],
        "gh": u.goal_minutes // 60, "gm": u.goal_minutes % 60, "stats": services.lifetime(u),
    })


@login_required
@require_POST
def set_pin(request):
    if request.user.is_staff:
        return redirect("control_settings")  # admins use a password instead
    form = PinForm(request.user, request.POST)
    if form.is_valid():
        request.user.set_pin(form.cleaned_data["new"])
        request.user.save(update_fields=["pin"])
        messages.success(request, "PIN set. Now nobody can log in as you just by knowing your reg number.")
    else:
        for errs in form.errors.values():
            for e in errs:
                messages.error(request, e)
    return redirect(_safe_next(request) or "profile")


@login_required
def people(request):
    """Roommates (and paid peeks) show progress. Everyone else is only a name with a lock."""
    me = request.user
    q, sort = request.GET.get("q", "").strip(), request.GET.get("sort", "week")
    everyone = User.objects.filter(onboarded=True, is_active=True)
    mine = services.visible_ids(me)
    rows = services.progress_rows(everyone.filter(pk__in=mine))
    key = {"streak": lambda r: r["u"].live_streak, "today": lambda r: r["seconds"]}.get(sort, lambda r: r["week_xp"])
    rows.sort(key=lambda r: (-key(r), r["u"].name.lower()))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    others = everyone.exclude(pk__in=mine).order_by("display_name", "pk")
    if q:
        others = others.filter(display_name__icontains=q)
        rows = [r for r in rows if q.casefold() in r["u"].name.casefold()]
    return render(request, "accounts/people.html", {
        "rows": rows, "mates": services.mate_ids(me), "q": q, "sort": sort, "alone": len(mine) == 1, "price": PEEK_PRICE,
        "page": Paginator(others, 40).get_page(request.GET.get("page"))})


def _peek_tries(session):
    """How many locked doors this student has knocked on today."""
    today = str(timezone.localdate())
    day, n = session.get("peeks") or (today, 0)
    session["peeks"] = [today, n + 1 if day == today else 1]
    return session["peeks"][1]


@login_required
def person(request, pk):
    p = get_object_or_404(User, pk=pk, onboarded=True, is_active=True)
    me = request.user
    if not services.can_see(me, p):
        return render(request, "accounts/locked.html", {
            "p": p, "price": PEEK_PRICE, "short": max(0, PEEK_PRICE - me.coins),
            "remark": peek_remark(request.session, me, services.today_log(me), p, PEEK_PRICE, _peek_tries(request.session))})
    have = set(p.badges.values_list("key", flat=True))
    return render(request, "accounts/person.html", {
        "p": p, "row": services.progress_rows(User.objects.filter(pk=pk))[0],
        "heat": services.heatmap(p), "stats": services.lifetime(p),
        "badges": [b for b in BADGES if b["key"] in have],
        "can_nudge": services.share_room(me, p), "mate": services.share_room(me, p),
        "paid": me.peeks.filter(target=p, date=timezone.localdate()).exists() and not services.share_room(me, p),
    })


@login_required
@require_POST
def peek(request, pk):
    p = get_object_or_404(User, pk=pk, onboarded=True, is_active=True)
    allowed, paid = services.buy_peek(request.user, p)
    if paid:
        messages.success(request, say(request.session, "peek_paid", them=p.first, price=PEEK_PRICE)["text"])
    return redirect("person", pk)  # not enough coins: the locked page explains


@login_required
def shop(request):
    u = request.user
    if request.method == "POST":
        item = next((i for i in SHOP if i["key"] == request.POST.get("item")), None)
        if item:
            ok, msg = services.buy(u, item)
            (messages.success if ok else messages.error)(request, msg)
        return redirect("shop")
    return render(request, "accounts/shop.html", {
        "items": [{**i, "have": i["key"] in u.owned or i["key"] == "cap", "worn": u.hat == i["key"]} for i in SHOP],
    })


HERE_SECONDS = 50  # the app pings every 20 seconds, so this survives one lost ping


@login_required
@require_POST
def ping(request):
    """
    Sent every few seconds while the app is on screen, and once with away=1 when it's hidden or closed.
    A page can only end its own presence, so closing one tab doesn't hide someone who has another one open.
    """
    now, tab = timezone.now(), request.POST.get("tab", "")[:20]
    me, was = User.objects.filter(pk=request.user.pk), request.user.online
    if request.POST.get("away") == "1":
        changed = me.filter(here_tab=tab).update(here_until=None, last_seen_at=now) and was
    else:
        changed = not was
        me.update(here_until=now + timedelta(seconds=HERE_SECONDS), here_tab=tab, last_seen_at=now)
    if changed:
        notify.person_changed(request.user)
    return HttpResponse(status=204)


def manifest(request):
    return JsonResponse({
        "name": settings.APP_NAME, "short_name": settings.APP_NAME, "start_url": "/home/", "display": "standalone",
        "background_color": "#ffffff", "theme_color": "#ffc21a",
        "icons": [{"src": static("img/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                  {"src": static("img/icon-512.png"), "sizes": "512x512", "type": "image/png"}],
    }, content_type="application/manifest+json")
