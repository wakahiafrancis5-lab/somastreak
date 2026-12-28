import json

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from . import notify
from .models import PushDevice


def worker(request):
    """The small script a phone keeps so it can show notifications while the app is closed."""
    r = render(request, "live/sw.js", content_type="text/javascript")
    r["Cache-Control"] = "no-cache"
    return r


@login_required
def push_key(request):
    return JsonResponse({"key": notify.keys().public})


@login_required
@require_POST
def push_on(request):
    try:
        d = json.loads(request.POST.get("device", ""))
        end, p, a = d["endpoint"], d["keys"]["p256dh"], d["keys"]["auth"]
        ok = notify.allowed(end) and len(end) <= 700 and len(p) <= 200 and len(a) <= 100
    except (ValueError, KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        return HttpResponseBadRequest()
    # A shared phone belongs to whoever is logged in now.
    PushDevice.objects.update_or_create(endpoint=end, defaults={"user": request.user, "p256dh": p, "auth": a})
    old = request.user.devices.order_by("-pk").values_list("pk", flat=True)[5:]
    PushDevice.objects.filter(pk__in=list(old)).delete()
    return HttpResponse(status=204)


@login_required
@require_POST
def push_off(request):
    request.user.devices.filter(endpoint=request.POST.get("endpoint", "")).delete()
    return HttpResponse(status=204)


@login_required
@require_POST
def nudge_seen(request, pk):
    request.user.nudges_in.filter(pk=pk).update(seen=True)
    return HttpResponse(status=204)
