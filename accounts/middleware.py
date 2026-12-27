from django.shortcuts import redirect
from django.urls import resolve

ALLOWED = {"welcome", "logout", "manifest"}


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
