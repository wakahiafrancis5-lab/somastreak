from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path("", views.join, name="join"),
    path("welcome/", views.welcome, name="welcome"),
    path("logout/", LogoutView.as_view(next_page="join"), name="logout"),
    path("me/", views.profile, name="profile"),
    path("me/pin/", views.set_pin, name="set_pin"),
    path("people/", views.people, name="people"),
    path("people/<int:pk>/", views.person, name="person"),
    path("people/<int:pk>/peek/", views.peek, name="peek"),
    path("shop/", views.shop, name="shop"),
    path("ping/", views.ping, name="ping"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
]
