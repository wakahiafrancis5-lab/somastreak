"""
python manage.py seed_demo          fill a fresh install with units, notes, quizzes and fake classmates
python manage.py seed_demo --clear  remove the fake classmates and everything they posted
"""
import random
from datetime import datetime, time, timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from rooms.models import Pact, PactMember, Room
from study.models import Course, DayLog, Material, MaterialFile, Question

COURSES = [
    ("SMA 2101", "Calculus I", "📐", 1, 1), ("ICS 2101", "Introduction to Programming", "💻", 1, 1),
    ("HRD 2101", "Communication Skills", "🗣️", 1, 1), ("SPH 2170", "Physics for Computing", "⚛️", 1, 1),
    ("SMA 2102", "Calculus II", "♾️", 1, 2), ("ICS 2102", "Data Structures", "🌳", 1, 2),
    ("ICS 2201", "Database Systems", "🗄️", 2, 1), ("ICS 2205", "Operating Systems", "⚙️", 2, 1),
]

NOTES = {
    "SMA 2101": [
        ("Week 1: Limits", "notes", [
            ("What a limit really asks", [
                "A limit asks where f(x) is heading as x gets close to a.",
                "It does not care what happens exactly at x = a.", "",
                "Example: f(x) = (x^2 - 1) / (x - 1) has no value at x = 1.",
                "But for x not equal to 1, f(x) = x + 1.", "So as x goes to 1, f(x) goes to 2.", "The limit is 2."]),
            ("Three moves for solving limits", [
                "1. Substitute first. If you get a number, stop. You are done.",
                "2. If you get 0/0, factorise and cancel, then substitute again.",
                "3. If there is a square root, multiply by the conjugate.", "",
                "Try: limit as x goes to 3 of (x^2 - 9) / (x - 3).",
                "Factorise: (x - 3)(x + 3) / (x - 3) = x + 3.", "Answer: 6."]),
            ("Continuity", [
                "f is continuous at a when all three are true:", "",
                "1. f(a) exists.", "2. The limit of f(x) as x goes to a exists.", "3. The two are equal.", "",
                "If you can draw it without lifting the pen, it is continuous there."])]),
        ("Week 2: Derivatives", "notes", [
            ("The derivative is a slope", [
                "f'(x) is the slope of the curve at x.",
                "Definition: the limit as h goes to 0 of (f(x + h) - f(x)) / h.", "",
                "For f(x) = x^2:", "((x + h)^2 - x^2) / h = (2xh + h^2) / h = 2x + h.",
                "As h goes to 0, this becomes 2x."]),
            ("Rules you will use every day", [
                "Power:     d/dx x^n = n x^(n-1)", "Product:   (uv)' = u'v + uv'",
                "Quotient:  (u/v)' = (u'v - uv') / v^2", "Chain:     (f(g(x)))' = f'(g(x)) g'(x)", "",
                "Example: d/dx (3x + 1)^4 = 4(3x + 1)^3 times 3 = 12(3x + 1)^3."])]),
        ("Practice paper A", "paper", [
            ("Practice paper A (demo, not a real exam)", [
                "Answer all questions. Time: 1 hour.", "",
                "1. Find the limit as x goes to 2 of (x^2 - 4) / (x - 2).   (4 marks)",
                "2. Differentiate y = x^3 - 5x + 7.   (3 marks)", "3. Differentiate y = (2x + 5)^6.   (4 marks)",
                "4. State the three conditions for continuity at x = a.   (3 marks)",
                "5. Find the slope of y = x^2 at x = 4.   (2 marks)"])])],
    "ICS 2101": [
        ("Week 1: Variables and types", "notes", [
            ("Variables", [
                "A variable is a name that points to a value.", "", "    age = 19", "    name = 'Achieng'",
                "    passed = True", "", "In Python, = means 'store this', and == means 'are these equal?'"]),
            ("Common types", [
                "int    whole numbers:    42", "float  decimals:         3.14", "str    text:             'hello'",
                "bool   True or False", "list   many values:      [1, 2, 3]", "",
                "input() always returns text. Convert it: int(input())."])]),
        ("Week 2: Loops", "notes", [
            ("for and while", [
                "Use for when you know how many times.", "", "    for i in range(3):", "        print(i)", "",
                "This prints 0, 1, 2. Not 3. This will be in the exam.", "",
                "Use while when you are waiting for something to change."])])],
    "HRD 2101": [("Week 1: The communication process", "slides", [
        ("Who says what to whom", [
            "Sender: has an idea and encodes it.", "Message: the idea in words, tone or gesture.",
            "Channel: speech, email, a noticeboard.", "Receiver: decodes it.", "Feedback: shows it landed.",
            "Noise: anything that gets in the way."])])],
}
QUESTIONS = {
    "SMA 2101": [
        ("What is the derivative of x^3?", "3x^2", "x^2", "3x", "x^4 / 4", "a", "Bring the power down, then subtract one from it."),
        ("What is the limit of (x^2 - 9)/(x - 3) as x goes to 3?", "0", "6", "9", "It does not exist", "b", "Cancel x - 3 to get x + 3, then substitute."),
        ("If substitution gives 0/0, what does it mean?", "The limit is 0", "The limit is 1", "You need more work", "There is no limit", "c", "0/0 is indeterminate. Factorise, cancel, and try again."),
        ("The derivative of a constant is…", "1", "The constant", "x", "0", "d", "A flat line has zero slope."),
        ("Which rule differentiates (2x + 5)^6?", "Product rule", "Chain rule", "Quotient rule", "Prayer", "b", "It is a function inside another function."),
        ("What is the slope of y = x^2 at x = 4?", "4", "16", "8", "2", "c", "y' = 2x, so 2 times 4 is 8."),
    ],
    "ICS 2101": [
        ("What does range(3) give you?", "1, 2, 3", "0, 1, 2", "0, 1, 2, 3", "3, 3, 3", "b", "It starts at 0 and stops before 3."),
        ("What type does input() return?", "int", "float", "str", "Depends what you type", "c", "Always text. Convert it yourself."),
        ("Which one compares two values?", "=", "==", ":=", "=>", "b", "A single = stores a value."),
        ("What is len('exam')?", "3", "4", "5", "Stressful", "b", "Four characters."),
        ("Which type holds True or False?", "str", "int", "bool", "list", "c", "Named after George Boole."),
    ],
}
PEOPLE = [("Achieng Odhiambo", "#ff8fc7", "crown", 120, .95), ("Brian Mutua", "#3d8bff", "phones", 60, .8),
          ("Wanjiru Njoroge", "#2fb573", "shades", 90, .9), ("Kiprono Cheruiyot", "#ff6b5e", "beanie", 45, .6),
          ("Fatuma Hassan", "#8a6cff", "cap", 150, .85), ("Otis Barasa", "#ffc21a", "", 30, .35)]


def make_pdf(pages):
    """A tiny PDF writer, so the demo needs no extra packages. pages = [(heading, [lines])]"""
    esc = lambda s: s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")  # noqa: E731
    objs, kids = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
                  b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                  b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"], []
    for n, (head, lines) in enumerate(pages, 1):
        t = f"1 0.76 0.1 rg 0 826 595 16 re f 0.11 0.14 0.2 rg BT /B 24 Tf 56 756 Td ({esc(head)}) Tj ET BT /F 14 Tf 24 TL 56 706 Td "
        t += " ".join(f"({esc(x)}) Tj T*" for x in lines) + f" ET BT /F 10 Tf 56 40 Td (Demo notes, page {n} of {len(pages)}) Tj ET"
        body = t.encode("latin-1")
        kids.append(f"{len(objs) + 1} 0 R")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {len(objs) + 2} 0 R "
                    "/Resources << /Font << /F 3 0 R /B 4 0 R >> >> >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)


class Command(BaseCommand):
    help = "Add demo units, notes, quizzes and classmates."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove demo classmates, their notes and room.")

    @transaction.atomic
    def handle(self, *args, **o):
        demo = User.objects.filter(username__startswith="DEMO/")
        if o["clear"]:
            for f in MaterialFile.objects.filter(material__uploader__in=demo):
                f.file.delete(save=False)
            Material.objects.filter(uploader__in=demo).delete()
            Question.objects.filter(author__in=demo).delete()
            Room.objects.filter(owner__in=demo).delete()
            demo.delete()
            return self.stdout.write("Demo classmates, notes, questions and room removed. Units were kept.")
        if demo.exists():
            return self.stdout.write("Demo data is already there. Use --clear first.")

        rnd = random.Random(7)
        today = timezone.localdate()
        courses = {}
        for code, title, emoji, y, s in COURSES:
            courses[code], _ = Course.objects.get_or_create(code=code, defaults={
                "title": title, "emoji": emoji, "year": y, "semester": s})
        users = []
        for i, (name, color, hat, goal, grit) in enumerate(PEOPLE, 1):
            u = User(username=f"DEMO/{i:03}", display_name=name, color=color, hat=hat, owned=[hat] if hat else [],
                     goal_minutes=goal, onboarded=True, date_joined=timezone.now() - timedelta(days=45))
            u.set_unusable_password()
            # A random PIN nobody knows, so demo accounts can't be used to log in.
            u.set_pin(str(random.SystemRandom().randrange(10**5, 10**6)))
            u.save()
            u.courses.set([courses[c] for c in ("SMA 2101", "ICS 2101", "HRD 2101")])
            run, logs = 0, []
            for back in range(44, -1, -1):
                d, hit = today - timedelta(days=back), rnd.random() < grit
                if back == 0:
                    mins, hit = int(goal * rnd.random() * .9), False
                else:
                    mins = int(goal * rnd.uniform(1, 1.7)) if hit else int(goal * rnd.choice([0, .2, .6]))
                xp = mins + (30 if hit else 0)
                u.xp += xp
                if hit:
                    run, u.streak_date = run + 1, d
                    u.best_streak = max(u.best_streak, run)
                elif back:
                    run = 0
                logs.append(DayLog(user=u, date=d, goal_minutes=goal, seconds=mins * 60, xp=xp,
                                   completed_at=timezone.make_aware(datetime.combine(d, time(20))) if hit else None))
            DayLog.objects.bulk_create(logs)
            u.streak = run
            u.sick_notes = 0
            u.save()
            users.append(u)
        for code, mats in NOTES.items():
            for i, (title, kind, pages) in enumerate(mats):
                m = Material.objects.create(course=courses[code], title=title, kind=kind, uploader=users[i % 3], order=10 * (i + 1))
                m.thanks.set(rnd.sample([u for u in users if u != m.uploader], rnd.randint(1, 4)))
                f = MaterialFile(material=m, mime="application/pdf")
                f.file.save("demo.pdf", ContentFile(make_pdf(pages)))
        for code, qs in QUESTIONS.items():
            for text, a, b, c, d, ok, why in qs:
                Question.objects.create(course=courses[code], text=text, a=a, b=b, c=c, d=d, correct=ok, why=why, author=users[0])
        room = Room.objects.create(name="No Supps Squad", emoji="🔥", owner=users[0], code="N0SUPPS")
        room.members.set(users[:4])
        pact = Pact.objects.create(room=room, creator=users[0], stake=200, min_minutes=30,
                                   start=today - timedelta(days=10), end=today + timedelta(days=19))
        PactMember.objects.bulk_create([PactMember(pact=pact, user=u) for u in users[:4]])
        self.stdout.write(self.style.SUCCESS("Done. Join the demo room with code N0SUPPS."))
