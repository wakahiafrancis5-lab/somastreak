from django.urls import path

from . import views

urlpatterns = [
    path("rooms/", views.rooms, name="rooms"),
    path("rooms/code/", views.enter_code, name="enter_code"),
    path("rooms/<int:pk>/", views.room, name="room"),
    path("rooms/<int:pk>/report/", views.report, name="report"),
    path("rooms/<int:pk>/leave/", views.leave, name="leave_room"),
    path("rooms/<int:pk>/kick/<int:uid>/", views.kick, name="kick"),
    path("rooms/<int:pk>/bet/", views.new_pact, name="new_pact"),
    path("bets/<int:pk>/<slug:action>/", views.pact_action, name="pact_action"),
    path("join/<str:code>/", views.join_room, name="join_room"),
    path("nudge/<int:uid>/", views.nudge, name="nudge"),
]
