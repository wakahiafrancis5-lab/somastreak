from django.urls import path

from . import views

urlpatterns = [
    path("sw.js", views.worker, name="sw"),
    path("push/key/", views.push_key, name="push_key"),
    path("push/on/", views.push_on, name="push_on"),
    path("push/off/", views.push_off, name="push_off"),
    path("nudges/<int:pk>/seen/", views.nudge_seen, name="nudge_seen"),
]
