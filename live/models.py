from django.conf import settings
from django.db import models


class PushKeys(models.Model):
    """This site's identity for phone notifications. Made by itself the first time it's needed."""

    private = models.TextField()
    public = models.CharField(max_length=120)


class PushDevice(models.Model):
    """A phone or browser that agreed to get notifications."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="devices")
    endpoint = models.CharField(max_length=700, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)
