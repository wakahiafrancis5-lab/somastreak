from django.conf import settings

from . import services


def app(request):
    ctx = {"APP_NAME": settings.APP_NAME, "CURRENCY": settings.CURRENCY}
    u = getattr(request, "user", None)
    if u and u.is_authenticated and not request.path.startswith("/admin/"):
        ctx["today"] = services.today_log(u)
        # A background refresh must not swallow pop-ups meant for the visible page.
        refresh = request.headers.get("X-Refresh")
        ctx["events"] = [] if refresh else request.session.pop("events", [])
        if not refresh and not request.path.startswith("/control/"):
            ctx["notice"] = u.notices.filter(seen=None).order_by("pk").first()
    return ctx
