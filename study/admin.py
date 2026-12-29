from django import forms
from django.contrib import admin
from django.db.models import Count

from .convert import OFFICE, VERSION, ConversionError, to_pdf
from .forms import fingerprint, sniff
from .models import Course, DayLog, Material, MaterialFile, Question


class FileForm(forms.ModelForm):
    class Meta:
        model = MaterialFile
        fields = ["file", "order"]

    def clean_file(self):
        f = self.cleaned_data["file"]
        if "file" in self.changed_data:
            kind = sniff(f)
            if not kind or kind == "locked":
                raise forms.ValidationError("PDF, PowerPoint, Word, JPG, PNG or WebP only, without a password.")
            self.instance.sha = fingerprint(f)
            if kind in OFFICE:
                try:
                    f, kind = to_pdf(f, kind), "application/pdf"
                    self.instance.converter = VERSION
                except ConversionError as e:
                    raise forms.ValidationError(str(e))
            self.instance.mime = kind
        return f


class FileInline(admin.TabularInline):
    model = MaterialFile
    form = FileForm
    extra = 1


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "emoji", "added_by")
    list_editable = ("emoji",)
    search_fields = ("code", "title")


@admin.action(description="Clear reports and show again")
def approve(modeladmin, request, queryset):
    for m in queryset:
        m.reports.clear()
    queryset.update(hidden=False, review="approved", review_note="")


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "kind", "uploader", "order", "hidden", "review", "n_reports", "created")
    list_editable = ("order", "hidden")
    list_filter = ("hidden", "review", "kind", "course")
    search_fields = ("title", "course__code")
    autocomplete_fields = ("course",)
    exclude = ("thanks", "reports", "uploader")
    inlines = [FileInline]
    actions = [approve]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(nr=Count("reports")).order_by("-nr", "-created")

    @admin.display(description="reports", ordering="nr")
    def n_reports(self, obj):
        return obj.nr

    def save_model(self, request, obj, form, change):
        if change and "order" in form.changed_data and obj.course.auto_order:
            Course.objects.filter(pk=obj.course_id).update(auto_order=False)
            self.message_user(request, f"{obj.course.code} now keeps your order. To let the AI arrange it again, tick \"arrange by itself\" on the course.")
        if not change:
            obj.uploader, obj.review = request.user, "approved"
        super().save_model(request, obj, form, change)


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("text", "course", "material", "page", "correct", "ai", "hidden", "author")
    list_editable = ("hidden",)
    list_filter = ("hidden", "ai", "course")
    exclude = ("flags",)
    raw_id_fields = ("material", "author")
    search_fields = ("text",)


@admin.register(DayLog)
class DayLogAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "minutes", "goal_minutes", "completed_at", "excused")
    list_filter = ("date",)
    search_fields = ("user__username", "user__display_name")
