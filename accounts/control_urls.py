from django.urls import path

from . import control as c

urlpatterns = [
    path("", c.overview, name="control"),
    path("posts/", c.posts, name="control_posts"),
    path("posts/<int:pk>/", c.post, name="control_post"),
    path("questions/<int:pk>/", c.question, name="control_question"),
    path("students/", c.students, name="control_students"),
    path("students/<int:pk>/", c.student, name="control_student"),
    path("settings/", c.settings_page, name="control_settings"),
    path("announce/", c.announce, name="control_announce"),
    path("notice/<int:pk>/", c.notice_seen, name="notice_seen"),
]
