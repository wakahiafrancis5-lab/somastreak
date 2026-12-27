from django.db import migrations

COURSES = [("CPE 312", "Fluid Mechanics", "💧"), ("CPE 315", "Particle Technology", "⚙️"), ("CPE 324", "Mass Transfer", "🧪")]
# Sample content from the first test version. A new database has none of it.
OLD = ["SMA 2101", "ICS 2101", "HRD 2101", "SPH 2170", "SMA 2102", "ICS 2102", "ICS 2201", "ICS 2205"]


def forward(apps, schema_editor):
    get = apps.get_model
    demo = list(get("accounts", "User").objects.filter(username__startswith="DEMO/").values_list("pk", flat=True))
    if demo:
        for f in get("study", "MaterialFile").objects.filter(material__uploader__in=demo):
            f.file.delete(save=False)
        get("study", "Material").objects.filter(uploader__in=demo).delete()
        get("study", "Question").objects.filter(author__in=demo).delete()
        get("rooms", "Room").objects.filter(owner__in=demo).delete()
        get("accounts", "User").objects.filter(pk__in=demo).delete()
        get("study", "Course").objects.filter(code__in=OLD, materials=None, questions=None).delete()
    for code, title, emoji in COURSES:
        get("study", "Course").objects.get_or_create(code=code, defaults={"title": title, "emoji": emoji})


class Migration(migrations.Migration):
    dependencies = [
        ("study", "0002_courses_by_code"),
        ("accounts", "0003_courses_by_code"),
        ("rooms", "0001_initial"),
    ]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
