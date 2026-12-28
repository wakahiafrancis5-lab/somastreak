import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

User = settings.AUTH_USER_MODEL
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(7))


class Room(models.Model):
    name = models.CharField(max_length=50)
    emoji = models.CharField(max_length=8, default="🔥")
    code = models.CharField(max_length=10, unique=True, default=new_code, editable=False)
    owner = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    members = models.ManyToManyField(User, related_name="rooms")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.name


class Pact(models.Model):
    """A friendly bet. The app keeps score; it never touches the money."""

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="pacts")
    creator = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    stake = models.PositiveIntegerField()
    min_minutes = models.PositiveSmallIntegerField(default=30)
    start = models.DateField()
    end = models.DateField()

    class Meta:
        ordering = ["-start", "-pk"]

    @property
    def state(self):
        today = timezone.localdate()
        return "open" if today < self.start else "running" if today <= self.end else "over"

    @property
    def days(self):
        return (self.end - self.start).days + 1

    @property
    def day_number(self):
        return min(self.days, (timezone.localdate() - self.start).days + 1)

    def last_judged_day(self):
        """Today is never judged until it is over."""
        return min(self.end, timezone.localdate() - timedelta(days=1))


class PactMember(models.Model):
    pact = models.ForeignKey(Pact, on_delete=models.CASCADE, related_name="players")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="pact_entries")
    broke_on = models.DateField(null=True, blank=True)
    settled = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["pact", "user"], name="one_entry_each")]


class Nudge(models.Model):
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name="nudges_out")
    to = models.ForeignKey(User, on_delete=models.CASCADE, related_name="nudges_in")
    text = models.CharField(max_length=120)
    date = models.DateField()
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ["-pk"]
        constraints = [models.UniqueConstraint(fields=["sender", "to", "date"], name="one_nudge_a_day")]


class Challenge(models.Model):
    """The same questions for the whole room, answered before a deadline."""

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="challenges")
    creator = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    title = models.CharField(max_length=160)
    questions = models.JSONField(default=list)  # question ids, in order
    created = models.DateTimeField(auto_now_add=True)
    ends = models.DateTimeField()
    settled = models.BooleanField(default=False)
    winner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-pk"]

    @property
    def open(self):
        return not self.settled and timezone.now() < self.ends


class ChallengeEntry(models.Model):
    challenge = models.ForeignKey(Challenge, on_delete=models.CASCADE, related_name="entries")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="challenge_entries")
    answers = models.JSONField(default=dict, blank=True)  # {"question id": true or false}
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["challenge", "user"], name="one_challenge_entry")]

    @property
    def score(self):
        return sum(1 for v in self.answers.values() if v)

    @property
    def seconds(self):
        return int((self.finished - self.started).total_seconds()) if self.finished else 0
