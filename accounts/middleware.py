from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import resolve, reverse
from django.utils import timezone

from .models import User

ALLOWED = {"welcome", "logout", "manifest", "ping"}


class BanMiddleware:
    """Someone the admin locked out sees why, and nothing else."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = request.user
        if u.is_authenticated and not u.is_staff and u.banned == "all" and request.path not in (reverse("logout"), reverse("manifest")):
            if request.headers.get("Accept") == "application/json" or request.path == reverse("ping"):
                return JsonResponse({"error": "This account is locked."}, status=403)
            return render(request, "accounts/banned.html", {"quiet": True}, status=403)
        return self.get_response(request)


class OnboardingMiddleware:
    """New students set a goal and pick units before seeing anything else."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = request.user
        if u.is_authenticated and not u.onboarded and not request.path.startswith(("/admin/", "/static/")):
            try:
                name = resolve(request.path_info).url_name
            except Exception:
                name = None
            if name and name not in ALLOWED:
                if name == "join_room":
                    request.session["after_welcome"] = request.path
                return redirect("welcome")
        return self.get_response(request)


class PresenceMiddleware:
    """Remembers when a student was last here. Writes at most twice a minute each."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = request.user
        if u.is_authenticated:
            now = timezone.now()
            if not u.last_seen_at or now - u.last_seen_at > timedelta(seconds=30):
                User.objects.filter(pk=u.pk).update(last_seen_at=now)
                u.last_seen_at = now
        return self.get_response(request)
