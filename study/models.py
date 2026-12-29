import re
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Count, Q
from django.utils import timezone

User = settings.AUTH_USER_MODEL


def clean_code(value):
    """'cpe324', 'CPE-324' and ' Cpe  324' are all 'CPE 324'."""
    value = " ".join((value or "").upper().split())
    m = re.fullmatch(r"([A-Z]+)[\s\-_./:]*(\d+[A-Z]?):?", value)
    return f"{m[1]} {m[2]}" if m else value


def clean_title(value):
    """MASS TRANSFER and mass transfer both become Mass Transfer. Mixed case is left alone."""
    value = " ".join((value or "").split())
    if value.isupper() or value.islower():
        small = {"and", "of", "the", "in", "to", "for", "a", "an", "on", "with"}
        roman = r"[ivx]+"
        value = " ".join(
            w.upper() if re.fullmatch(roman, w) else w if i and w in small else w.capitalize()
            for i, w in enumerate(value.lower().split()))
    return value


class Course(models.Model):
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=120)
    emoji = models.CharField(max_length=8, default="📘")
    added_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    auto_order = models.BooleanField("arrange by itself", default=True, help_text="Untick to keep the order you set by hand.")
    changed_at = models.DateTimeField(null=True, blank=True, editable=False)   # last time notes were added
    arranged_at = models.DateTimeField(null=True, blank=True, editable=False)
    arranged_ai = models.BooleanField(default=False, editable=False)
    arrange_tried = models.DateTimeField(null=True, blank=True, editable=False)
    arranging_since = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.title}"

    def save(self, *a, **k):
        self.code = clean_code(self.code)
        super().save(*a, **k)

    @classmethod
    def shelf(cls, code, title, user=None):
        """Find the shelf for a course code, or build it. One code is always one shelf."""
        c, new = cls.objects.get_or_create(code=clean_code(code), defaults={"title": clean_title(title), "added_by": user})
        return c, new


class MaterialQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self if user.is_staff else self.filter(Q(hidden=False) | Q(uploader=user))

    def on_shelf(self, user):
        """Like visible_to, but the admin's shelves stay as clean as everyone else's."""
        return self.filter(Q(hidden=False) | Q(uploader=user))

    def with_counts(self):
        # Django drops a model's default order once a query counts something, so ask for it out loud.
        return self.annotate(n_thanks=Count("thanks", distinct=True)).select_related("course", "uploader").order_by("order", "created")


class Material(models.Model):
    class Kind(models.TextChoices):
        NOTES = "notes", "Notes"
        SLIDES = "slides", "Slides"
        PAST_PAPER = "paper", "Past paper"
        CAT = "cat", "CAT / assignment"
        BOOK = "book", "Textbook"
        OTHER = "other", "Other"

    ICONS = {"notes": "📝", "slides": "📊", "paper": "🏆", "cat": "⚔️", "book": "📚", "other": "📎"}

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="materials")
    title = models.CharField(max_length=140)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.NOTES)
    uploader = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="materials")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lower numbers come first on the unit path.")
    topic = models.CharField(max_length=100, blank=True, help_text="What it covers, in a few words. Written by the AI.")
    gist = models.TextField(null=True, blank=True, editable=False)  # the first words inside, used for arranging
    hidden = models.BooleanField(default=False)
    # "" not looked at yet, checking, ok, unsure, held (waits for the admin), approved (by the admin). See review.py.
    review = models.CharField(max_length=8, blank=True, default="", db_index=True)
    review_note = models.CharField(max_length=200, blank=True)
    review_at = models.DateTimeField(null=True, blank=True, editable=False)
    thanks = models.ManyToManyField(User, blank=True, related_name="thanked")
    reports = models.ManyToManyField(User, blank=True, related_name="reported")
    created = models.DateTimeField(auto_now_add=True)

    objects = MaterialQuerySet.as_manager()

    class Meta:
        ordering = ["order", "created"]

    def __str__(self):
        return self.title

    @property
    def icon(self):
        return self.ICONS.get(self.kind, "📎")


def upload_path(instance, filename):
    ext = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[instance.mime]
    return f"materials/{instance.material_id}/{uuid.uuid4().hex}.{ext}"


class MaterialFile(models.Model):
    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="files")
    file = models.FileField(upload_to=upload_path)
    mime = models.CharField(max_length=20)
    sha = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    converter = models.PositiveSmallIntegerField(default=0, editable=False)
    pages = models.PositiveSmallIntegerField(default=0, editable=False)  # 0 = not counted yet
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]


class DayLog(models.Model):
    """One row per student per day. The single source of truth for streaks, reports and bets."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="logs")
    date = models.DateField()
    goal_minutes = models.PositiveSmallIntegerField()
    seconds = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    excused = models.BooleanField(default=False, help_text="Missed, but covered by a sick note.")
    xp = models.PositiveIntegerField(default=0)
    quiz_correct = models.PositiveSmallIntegerField(default=0)
    nudges_sent = models.PositiveSmallIntegerField(default=0)
    uploads = models.PositiveSmallIntegerField(default=0)
    opened = models.JSONField(default=list, blank=True)
    quests_done = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="one_log_per_day")]

    @property
    def minutes(self):
        return self.seconds // 60

    @property
    def goal_seconds(self):
        return self.goal_minutes * 60

    @property
    def percent(self):
        return min(100, int(100 * self.seconds / self.goal_seconds)) if self.goal_seconds else 0

    @property
    def left_minutes(self):
        return max(0, -(-(self.goal_seconds - self.seconds) // 60))


class MaterialProgress(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reading")
    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="progress")
    seconds = models.PositiveIntegerField(default=0)
    page = models.PositiveIntegerField(default=1)
    pages = models.PositiveIntegerField(default=0)
    done = models.BooleanField(default=False)
    rewarded = models.BooleanField(default=False)
    page_seconds = models.JSONField(default=dict, blank=True)  # {"7": 42}: how long each page was on screen
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]
        constraints = [models.UniqueConstraint(fields=["user", "material"], name="one_progress_each")]

    @property
    def percent(self):
        if self.done or not self.pages:
            return 100 if self.done else 0
        far = len(self.pages_read) if self.page_seconds else self.page
        return min(99, int(100 * far / self.pages))

    @property
    def pages_read(self):
        return {int(k) for k, v in self.page_seconds.items() if v >= settings.PAGE_READ_SECONDS}


class Question(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="questions")
    material = models.ForeignKey(Material, null=True, blank=True, on_delete=models.SET_NULL, related_name="questions")
    block = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    page = models.PositiveSmallIntegerField(null=True, blank=True)
    ai = models.BooleanField("written by AI", default=False)
    hidden = models.BooleanField(default=False)
    flags = models.ManyToManyField(User, blank=True, related_name="+")
    text = models.CharField(max_length=700)
    a = models.CharField(max_length=300)
    b = models.CharField(max_length=300)
    c = models.CharField(max_length=300, blank=True)
    d = models.CharField(max_length=300, blank=True)
    correct = models.CharField(max_length=1, choices=[(x, x.upper()) for x in "abcd"])
    why = models.CharField("explanation", max_length=900, blank=True)
    author = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.text[:60]

    @property
    def options(self):
        return [(k, getattr(self, k)) for k in "abcd" if getattr(self, k)]


class Exam(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="exams")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=[("Exam", "Exam"), ("CAT", "CAT"), ("Supp", "Supp")], default="Exam")
    date = models.DateField()

    class Meta:
        ordering = ["date"]


class PageSet(models.Model):
    """AI questions for one block of pages. Made once, then shared by everyone who reads those pages."""

    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="page_sets")
    block = models.PositiveSmallIntegerField()
    state = models.CharField(max_length=8, default="new")  # new, cooking, ready, failed
    updated = models.DateTimeField(auto_now=True)
    batch = models.PositiveSmallIntegerField(default=0)  # how many times fresh questions were added after the first set
    more = models.CharField(max_length=8, blank=True, default="")  # fresh ones: "", cooking, failed
    more_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["material", "block"], name="one_set_per_block")]


class Checkpoint(models.Model):
    """One student's quiz on one block of pages."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="checkpoints")
    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="checkpoints")
    block = models.PositiveSmallIntegerField()
    answers = models.JSONField(default=dict, blank=True)  # this round: {"question id": null, true or false}
    seen = models.JSONField(default=list, blank=True)  # question ids, oldest first
    fresh = models.PositiveSmallIntegerField(default=0)  # sets of new questions written for this student on fresh_on
    fresh_on = models.DateField(null=True, blank=True)
    tries = models.PositiveSmallIntegerField(default=0)
    ran = models.PositiveSmallIntegerField(default=0)
    passed = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "material", "block"], name="one_checkpoint_each")]


class AskLog(models.Model):
    """Questions put to the AI helper. Private to the student; also used for the daily limit."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="asks")
    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="+")
    page = models.PositiveSmallIntegerField(default=1)
    question = models.CharField(max_length=600)
    answer = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]


class PageIndex(models.Model):
    """What is on every page of a material, so the reader can suggest where to go. Built by goto.py."""

    material = models.OneToOneField(Material, on_delete=models.CASCADE, related_name="index")
    sig = models.TextField(blank=True)  # which files it describes
    state = models.CharField(max_length=10, default="new")  # new, building, ready, scan (no text inside), failed
    data = models.JSONField(default=dict)
    updated = models.DateTimeField(default=timezone.now)


class PageHint(models.Model):
    """The AI's guesses for one page. Asked once, then shared by everyone on that page."""

    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="+")
    page = models.PositiveSmallIntegerField()
    sig = models.TextField(blank=True)
    data = models.JSONField(default=list)
    by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["material", "page"], name="one_hint_per_page")]
