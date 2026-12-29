from django.urls import path

from . import views

urlpatterns = [
    path("home/", views.home, name="home"),
    path("units/", views.units, name="units"),
    path("units/<int:pk>/", views.unit, name="unit"),
    path("units/<int:pk>/enrol/", views.enrol, name="enrol"),
    path("units/<int:pk>/arrange/", views.arrange_now, name="arrange_now"),
    path("units/<int:pk>/quiz/", views.quiz, name="quiz"),
    path("units/<int:pk>/quiz/add/", views.add_question, name="add_question"),
    path("quiz/<int:pk>/answer/", views.answer, name="answer"),
    path("library/", views.library, name="library"),
    path("library/mine/", views.my_posts, name="my_posts"),
    path("library/new/", views.upload, name="upload"),
    path("read/<int:pk>/", views.read, name="read"),
    path("read/<int:pk>/check/<int:block>/", views.checkpoint, name="checkpoint"),
    path("read/<int:pk>/check/<int:block>/cook/", views.cook, name="cook"),
    path("read/<int:pk>/check/<int:block>/run/", views.run_away, name="run_away"),
    path("read/<int:pk>/goto/", views.go_to, name="go_to"),
    path("read/<int:pk>/ask/", views.ask, name="ask"),
    path("questions/<int:pk>/flag/", views.flag_question, name="flag_question"),
    path("read/<int:pk>/<slug:action>/", views.material_action, name="material_action"),
    path("files/<int:pk>/", views.material_file, name="material_file"),
    path("beat/", views.beat, name="beat"),
    path("exams/add/", views.add_exam, name="add_exam"),
    path("exams/<int:pk>/delete/", views.delete_exam, name="delete_exam"),
]
