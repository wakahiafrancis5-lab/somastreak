import hashlib
import re

from django import forms
from django.conf import settings
from django.utils import timezone

from .convert import office_kind
from .models import Course, Exam, Question, clean_code, clean_title


def sniff(f):
    """Trust the bytes, not the file name."""
    head = f.read(1024)
    f.seek(0)
    if b"%PDF-" in head:
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return office_kind(f)


def fingerprint(f):
    h = hashlib.sha256()
    for chunk in f.chunks():
        h.update(chunk)
    f.seek(0)
    return h.hexdigest()


class ManyFiles(forms.ClearableFileInput):
    allow_multiple_selected = True


class ManyFilesField(forms.FileField):
    widget = ManyFiles(attrs={"accept": ".pdf,.pptx,.ppt,.ppsx,.docx,.doc,.odp,.odt,image/png,image/jpeg,image/webp"})

    def clean(self, data, initial=None):
        files = [super(ManyFilesField, self).clean(f, initial) for f in (data or [None])]
        if len(files) > settings.MAX_FILES_PER_MATERIAL:
            raise forms.ValidationError(f"At most {settings.MAX_FILES_PER_MATERIAL} files at once.")
        for f in files:
            if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
                raise forms.ValidationError(f"{f.name} is over {settings.MAX_UPLOAD_MB} MB. Compress it or split it.")
            f.sniffed = sniff(f)
            if f.sniffed == "locked":
                raise forms.ValidationError(f"{f.name} has a password. Remove it, then post again.")
            if not f.sniffed:
                raise forms.ValidationError(f"{f.name} is not a PDF, PowerPoint, Word file or photo.")
        return files


class CourseFields(forms.Form):
    """Course code and title, typed by hand. Shared by posting notes and adding a course."""

    code = forms.CharField(max_length=20, label="Course code",
                           widget=forms.TextInput(attrs={"placeholder": "e.g. CPE 324", "list": "codes", "autocomplete": "off",
                                                         "autocapitalize": "characters"}))
    course_title = forms.CharField(max_length=120, required=False, label="Course title",
                                   widget=forms.TextInput(attrs={"placeholder": "e.g. Mass Transfer", "autocomplete": "off"}))

    def clean_code(self):
        code = clean_code(self.cleaned_data["code"])
        if not re.fullmatch(r"[A-Z]{2,8} \d{1,5}[A-Z]?", code):
            raise forms.ValidationError("A course code looks like CPE 324: letters, then numbers.")
        return code

    def clean(self):
        d = super().clean()
        d["course_title"] = clean_title(d.get("course_title"))
        if d.get("code") and not d["course_title"] and not Course.objects.filter(code=d["code"]).exists():
            self.add_error("course_title", "This course is new here. Add its title too.")
        return d


class UploadForm(CourseFields):
    files = ManyFilesField(label="Notes and papers")


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ["text", "a", "b", "c", "d", "correct", "why"]
        labels = {"text": "Question", "a": "Answer A", "b": "Answer B", "c": "Answer C (optional)",
                  "d": "Answer D (optional)", "correct": "Which one is right?", "why": "Why? (optional)"}

    def clean(self):
        d = super().clean()
        if d.get("correct") and not d.get(d["correct"]):
            self.add_error("correct", "That answer is empty.")
        return d


class ExamForm(forms.ModelForm):
    class Meta:
        model = Exam
        fields = ["course", "kind", "date"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, user, *a, **k):
        super().__init__(*a, **k)
        self.fields["course"].queryset = user.courses.all()

    def clean_date(self):
        d = self.cleaned_data["date"]
        if d < timezone.localdate():
            raise forms.ValidationError("That date has passed. So, hopefully, did you.")
        return d
