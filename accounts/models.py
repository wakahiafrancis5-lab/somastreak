import re
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

LEVELS = [
    "Fresher", "Back-bencher", "Note Borrower", "Library Regular", "Group Work Carrier",
    "CAT Slayer", "Past Paper Prophet", "Lecturer's Favourite", "Dean's List Material",
    "First Class Threat", "Graduand",
]
COLORS = ["#ffc21a", "#ff6b5e", "#2fb573", "#3d8bff", "#ff8fc7", "#8a6cff"]


def clean_reg(value):
    """'cpe/01/2024 ' and 'CPE/01/2024' are the same student."""
    return re.sub(r"\s+", "", value or "").upper()


def xp_for_level(n):
    """Total XP needed to reach level n (level 1 needs 0)."""
    return 60 * n * (n - 1)


class User(AbstractUser):
    """username holds the registration number. It is private: never show it to other students."""

    display_name = models.CharField("name", max_length=60, blank=True)
    pin = models.CharField(max_length=128, blank=True, editable=False)
    pin_fails = models.PositiveSmallIntegerField(default=0, editable=False)
    pin_locked_until = models.DateTimeField(null=True, blank=True)

    goal_minutes = models.PositiveSmallIntegerField(
        default=60, validators=[MinValueValidator(10), MaxValueValidator(960)]
    )
    onboarded = models.BooleanField(default=False)
    courses = models.ManyToManyField("study.Course", blank=True, related_name="students")

    xp = models.PositiveIntegerField(default=0)
    coins = models.PositiveIntegerField(default=30)
    sick_notes = models.PositiveSmallIntegerField(default=1)
    streak = models.PositiveIntegerField(default=0)
    streak_date = models.DateField(null=True, blank=True)
    best_streak = models.PositiveIntegerField(default=0)
    last_beat_at = models.DateTimeField(null=True, blank=True)

    last_seen_at = models.DateTimeField(null=True, blank=True)
    here_until = models.DateTimeField(null=True, blank=True, editable=False)
    here_tab = models.CharField(max_length=20, blank=True, editable=False)  # the open page that said "I'm here" last

    # Set by the admin. "post" stops posting only, "all" shuts them out. No end date means until the admin lifts it.
    ban = models.CharField(max_length=4, blank=True, default="", choices=[("", "none"), ("post", "can't post"), ("all", "locked out")])
    ban_until = models.DateTimeField(null=True, blank=True)
    ban_why = models.CharField(max_length=300, blank=True)

    color = models.CharField(max_length=7, default=COLORS[0])
    hat = models.CharField(max_length=20, default="cap", blank=True)
    owned = models.JSONField(default=list, blank=True)

    def __str__(self):
        return f"{self.name} ({self.username})"

    @property
    def name(self):
        return self.display_name or self.username

    @property
    def first(self):
        return self.name.split()[0] if self.name.split() else self.name

    @property
    def banned(self):
        """'post', 'all' or '' as of now."""
        return "" if self.ban_until and self.ban_until <= timezone.now() else self.ban

    @property
    def ban_ends(self):
        if not self.ban_until:
            return "until the admin lifts it"
        t = timezone.localtime(self.ban_until)
        return f"until {t.day} {t:%b at %H:%M}"

    @property
    def live_streak(self):
        """The streak as of now, even if the student has not opened the app for days."""
        if not self.streak_date:
            return 0
        missed = (timezone.localdate() - self.streak_date).days - 1
        return self.streak if missed <= self.sick_notes else 0

    @property
    def studying_now(self):
        return bool(self.last_beat_at and timezone.now() - self.last_beat_at < timedelta(seconds=45))

    @property
    def online(self):
        """
        True only while the app is on their screen. Leaving or switching away ends it at once (see accounts.views.ping).
        here_until covers a dead battery or lost internet, when the phone can't say goodbye.
        """
        return bool(self.here_until and self.here_until > timezone.now())

    @property
    def last_seen(self):
        if not self.last_seen_at:
            return "not seen yet"
        ago = timezone.now() - self.last_seen_at
        t, today = timezone.localtime(self.last_seen_at), timezone.localdate()
        minutes = int(ago.total_seconds() // 60)
        if minutes < 1:
            return "last seen just now"
        if minutes < 60:
            return f"last seen {minutes} min ago"
        if t.date() == today:
            return f"last seen today at {t:%H:%M}"
        if t.date() == today - timedelta(days=1):
            return f"last seen yesterday at {t:%H:%M}"
        if (today - t.date()).days < 7:
            return f"last seen {t:%A} at {t:%H:%M}"
        return f"last seen {t.day} {t:%b %Y}" if t.year != today.year else f"last seen {t.day} {t:%b}"

    @property
    def level(self):
        n = 1
        while self.xp >= xp_for_level(n + 1):
            n += 1
        return n

    @property
    def level_title(self):
        return LEVELS[min(self.level, len(LEVELS)) - 1]

    @property
    def level_percent(self):
        lo, hi = xp_for_level(self.level), xp_for_level(self.level + 1)
        return int(100 * (self.xp - lo) / (hi - lo))

    @property
    def xp_to_next(self):
        return xp_for_level(self.level + 1) - self.xp

    def set_pin(self, raw):
        self.pin = make_password(raw) if raw else ""

    def check_pin(self, raw):
        return check_password(raw, self.pin)


class Badge(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="badges")
    key = models.CharField(max_length=30)
    earned = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="one_badge_each")]


class Peek(models.Model):
    """Paid access to one student's progress. Lasts until midnight."""

    viewer = models.ForeignKey(User, on_delete=models.CASCADE, related_name="peeks")
    target = models.ForeignKey(User, on_delete=models.CASCADE, related_name="peeked_by")
    date = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["viewer", "target", "date"], name="one_peek_a_day")]


class Notice(models.Model):
    """A message from the admin to one student. It pops up until they press the button."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notices")
    kind = models.CharField(max_length=5, default="info", choices=[("warn", "warning"), ("ban", "ban"), ("info", "note")])
    text = models.CharField(max_length=500)
    by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-pk"]


class Site(models.Model):
    """The admin's switches. There is only ever one row."""

    signups = models.BooleanField(default=True)
    posting = models.BooleanField(default=True)
    hold_all = models.BooleanField(default=False)
    banner = models.CharField(max_length=300, blank=True)

    @classmethod
    def now(cls):
        return cls.objects.get_or_create(pk=1)[0]
