from django.conf import settings
from django.contrib import admin
from django.shortcuts import redirect
from django.urls import include, path, reverse
from django.utils.http import urlencode

admin.site.site_header = f"{settings.APP_NAME} admin"
admin.site.site_title = settings.APP_NAME
admin.site.index_title = "Run the place"


def one_door(request, extra_context=None):
    """Everyone logs in on the front page, where wrong passwords are counted."""
    return redirect(f"{reverse('join')}?{urlencode({'next': request.GET.get('next') or '/admin/'})}")


admin.site.login = one_door

urlpatterns = [
    path("admin/", admin.site.urls),
    path("control/", include("accounts.control_urls")),
    path("", include("accounts.urls")),
    path("", include("study.urls")),
    path("", include("rooms.urls")),
    path("", include("live.urls")),
]
