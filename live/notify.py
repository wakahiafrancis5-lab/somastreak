"""
Sends news to open pages (web sockets) and to phones where the app is closed (push notifications).
Nothing here may ever break the page that caused the news, so failures are only logged.
"""
import asyncio
import base64
import json
import logging
import os
import threading
from urllib.parse import urlsplit

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import connection, transaction

from .models import PushDevice, PushKeys

log = logging.getLogger(__name__)
# Only the real notification services, so a made-up address can't turn this server against somebody else.
SERVICES = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")

LOOP = None  # the server's event loop, noted when the first page connects
BESIDE = "beside"


def group(user_id):
    return f"user-{user_id}"


def send(user_ids, **news):
    """Deliver to every open page of these students, right now."""
    ids = set(user_ids)
    if not ids:
        return

    async def deliver():
        layer = get_channel_layer()
        for i in ids:
            await layer.group_send(group(i), {"type": "news", "news": news})

    try:
        if threading.current_thread().name == BESIDE and LOOP and LOOP.is_running():
            asyncio.run_coroutine_threadsafe(deliver(), LOOP)  # a background job hands it to the server's own loop
        else:
            async_to_sync(deliver)()
    except Exception:
        log.exception("Live update not sent")


def room_changed(*rooms):
    """Somebody's status, progress, bet or challenge changed: open pages of these rooms refresh themselves."""
    from accounts.models import User
    ids = [r.pk for r in rooms]
    if ids:
        send(User.objects.filter(rooms__in=ids).values_list("pk", flat=True), t="refresh")


def person_changed(user):
    room_changed(*user.rooms.all())


# ---------- phone notifications ----------
def keys():
    k = PushKeys.objects.order_by("pk").first()
    if k:
        return k
    from cryptography.hazmat.primitives import serialization as s
    from py_vapid import Vapid02
    v = Vapid02()
    v.generate_keys()
    raw = v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint)
    private = v.private_key.private_numbers().private_value.to_bytes(32, "big")
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    PushKeys.objects.create(private=b64(private), public=b64(raw))
    return PushKeys.objects.order_by("pk").first()  # if two requests raced, everyone uses the first


def allowed(endpoint):
    try:
        u = urlsplit(endpoint)
        port = u.port
    except ValueError:
        return False
    host = u.hostname or ""
    return u.scheme == "https" and port in (None, 443) and any(host == x or (x[0] == "." and host.endswith(x)) for x in SERVICES)


def _post(device, message, private):
    from pywebpush import webpush
    site = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    webpush({"endpoint": device.endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth}}, json.dumps(message),
            vapid_private_key=private, vapid_claims={"sub": f"https://{site}" if site else "mailto:admin@example.com"},
            ttl=60 * 60 * 12, timeout=10, headers={"Urgency": "high"})


def _beside(work):
    threading.Thread(target=work, daemon=True, name=BESIDE).start()


def push(users, title, body, url):
    """Notify phones. Runs beside the request, so nobody waits for it. Returns how many devices it will try."""
    devices = list(PushDevice.objects.filter(user__in=users)) if users else []
    if not devices:
        return 0
    private, message = keys().private, {"title": title, "body": body, "url": url}

    def work():
        from pywebpush import WebPushException
        try:
            for d in devices:
                try:
                    _post(d, message, private)
                except WebPushException as e:
                    code = getattr(e.response, "status_code", None)
                    if code in (404, 410):  # uninstalled, or permission taken back
                        PushDevice.objects.filter(pk=d.pk).delete()
                    else:
                        log.warning("Push refused (%s): %s", code, str(e)[:200])
                except Exception as e:
                    log.warning("Push failed: %s", e)
        finally:
            connection.close()

    transaction.on_commit(lambda: _beside(work))
    return len(devices)


def tell(users, *, title, body, url, **news):
    """On screen for whoever has the app open, a phone notification for everyone else."""
    users = list(users)
    here = [u for u in users if u.online]
    send([u.pk for u in users], t="note", title=title, body=body, url=url, **news)
    return push([u for u in users if u not in here], title, body, url)
