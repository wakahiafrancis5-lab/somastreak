from django.conf import settings
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = f"{settings.APP_NAME} admin"
admin.site.site_title = settings.APP_NAME
admin.site.index_title = "Run the place"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("study.urls")),
    path("", include("rooms.urls")),
    path("", include("live.urls")),
]
