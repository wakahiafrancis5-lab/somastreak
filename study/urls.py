from django.urls import path

from . import views

urlpatterns = [
    path("home/", views.home, name="home"),
    path("units/", views.units, name="units"),
    path("units/<int:pk>/", views.unit, name="unit"),
    path("units/<int:pk>/enrol/", views.enrol, name="enrol"),
    path("units/<int:pk>/quiz/", views.quiz, name="quiz"),
    path("units/<int:pk>/quiz/add/", views.add_question, name="add_question"),
    path("quiz/<int:pk>/answer/", views.answer, name="answer"),
    path("library/", views.library, name="library"),
    path("library/mine/", views.my_posts, name="my_posts"),
    path("library/new/", views.upload, name="upload"),
    path("read/<int:pk>/", views.read, name="read"),
    path("read/<int:pk>/<slug:action>/", views.material_action, name="material_action"),
    path("files/<int:pk>/", views.material_file, name="material_file"),
    path("beat/", views.beat, name="beat"),
    path("exams/add/", views.add_exam, name="add_exam"),
    path("exams/<int:pk>/delete/", views.delete_exam, name="delete_exam"),
]
