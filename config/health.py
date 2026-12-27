from django.http import HttpResponse


class HealthMiddleware:
    """Answers Railway's health check before host checks and the HTTPS redirect get in the way."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return HttpResponse("ok") if request.path == "/healthz" else self.get_response(request)
