import io
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
import zipfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import control
from accounts.models import Notice, Site, User
from rooms.models import Challenge, Pact, PactMember, Room
from rooms.services import month_report, scoreboard
from study import ai, arrange, checkpoints, goto, indexer, pages, review, services
from study.remarks import LINES, say
from study.convert import ConversionError, find_soffice
from study.metafile import SYMBOL, draw_emf, draw_wmf, redraw
from study.officefix import redraw_formulas
from study.models import Checkpoint, Course, DayLog, Material, MaterialFile, MaterialProgress, PageHint, PageIndex, PageSet, Question, clean_code, clean_title

MEDIA = tempfile.mkdtemp()
NOW = timezone.now


def student(reg="A1/1", name="Test Student", goal=10, **k):
    u = User(username=reg, display_name=name, goal_minutes=goal, onboarded=True, sick_notes=0, **k)
    u.set_unusable_password()
    u.save()
    return u


def hit(u, days_ago, minutes=60, done=True):
    d = timezone.localdate() - timedelta(days=days_ago)
    return DayLog.objects.create(user=u, date=d, goal_minutes=u.goal_minutes, seconds=minutes * 60,
                                 completed_at=NOW() if done else None)


class TimerTests(TestCase):
    def setUp(self):
        self.u = student()
        self.t = NOW()

    def at(self, s, **k):
        return services.beat(self.u, now=self.t + timedelta(seconds=s), **k)

    def test_counts_real_time_only(self):
        self.at(0, start=True)
        self.assertEqual(self.at(15)["seconds"], 15)
        self.assertEqual(self.at(15)["seconds"], 15)      # double ping
        self.assertEqual(self.at(22, stop=True)["seconds"], 22)
        self.assertEqual(self.at(40)["seconds"], 22)      # after stop, nothing
        self.assertEqual(self.at(400)["seconds"], 22)     # long silence earns nothing

    def test_many_tabs_do_not_multiply(self):
        self.at(0, start=True)
        self.at(0.5, start=True)
        for s in range(1, 61):
            r = self.at(s)
            r = self.at(s + 0.4)
        self.assertLessEqual(r["seconds"], 61)

    def test_goal_gives_streak_once(self):
        hit(self.u, 1)
        User.objects.update(streak=1, streak_date=timezone.localdate() - timedelta(days=1))
        services.today_log(self.u)
        DayLog.objects.filter(date=timezone.localdate()).update(seconds=590)
        self.at(0, start=True)
        r = self.at(15)
        self.assertTrue(r["done"])
        self.assertEqual(r["streak"], 2)
        self.assertIn("goal", [e["type"] for e in r["events"]])
        r = self.at(30)
        self.assertEqual(r["streak"], 2)
        self.assertNotIn("goal", [e["type"] for e in r["events"]])

    def test_goal_change_waits_until_tomorrow(self):
        services.today_log(self.u)
        services.change_goal(self.u, 300)
        self.u.save()
        self.assertEqual(services.today_log(self.u).goal_minutes, 10)


class StreakTests(TestCase):
    def test_missed_day_kills_streak(self):
        u = student(streak=5, streak_date=timezone.localdate() - timedelta(days=2))
        self.assertEqual(u.live_streak, 0)
        services.today_log(u)
        u.refresh_from_db()
        self.assertEqual(u.streak, 0)

    def test_sick_note_saves_it(self):
        u = student(streak=5, streak_date=timezone.localdate() - timedelta(days=2))
        User.objects.update(sick_notes=1)
        u.refresh_from_db()
        self.assertEqual(u.live_streak, 5)
        services.today_log(u)
        u.refresh_from_db()
        self.assertEqual((u.streak, u.sick_notes), (5, 0))
        self.assertTrue(DayLog.objects.get(user=u, date=timezone.localdate() - timedelta(days=1)).excused)


class BetTests(TestCase):
    def setUp(self):
        self.a, self.b, self.c = student("A", "Ann"), student("B", "Ben"), student("C", "Cat")
        self.room = Room.objects.create(name="R", owner=self.a)
        self.room.members.set([self.a, self.b, self.c])
        t = timezone.localdate()
        self.p = Pact.objects.create(room=self.room, stake=300, min_minutes=30, start=t - timedelta(days=3), end=t + timedelta(days=5))
        for u in (self.a, self.b, self.c):
            PactMember.objects.create(pact=self.p, user=u)
        for d in (3, 2, 1):
            hit(self.a, d)
            hit(self.c, d)
        hit(self.b, 3)
        hit(self.b, 2, minutes=12)  # hit a tiny goal, but under the bet's minimum
        hit(self.b, 1)

    def test_who_pays(self):
        s = scoreboard(self.p)
        self.assertEqual([x.user for x in s["out"]], [self.b])
        self.assertEqual(s["out"][0].broke_on, timezone.localdate() - timedelta(days=2))
        self.assertEqual((s["pot"], s["share"]), (300, 150))

    def test_today_is_never_judged(self):
        self.assertIsNone(PactMember.objects.get(user=self.a).broke_on)
        scoreboard(self.p)
        self.assertIsNone(PactMember.objects.get(user=self.a).broke_on)

    def test_debtor_cannot_clear_own_fine(self):
        scoreboard(self.p)
        e = PactMember.objects.get(user=self.b)
        for u, ok in ((self.b, False), (self.a, True)):
            self.client.force_login(u)
            self.client.post(reverse("pact_action", args=[self.p.pk, "settle"]), {"player": e.pk})
            e.refresh_from_db()
            self.assertEqual(e.settled, ok)

    def test_cannot_leave_or_join_late(self):
        self.client.force_login(self.a)
        self.client.post(reverse("leave_room", args=[self.room.pk]))
        self.assertTrue(self.room.members.filter(pk=self.a.pk).exists())
        late = student("D", "Dan")
        late.set_pin("1234")
        late.save()
        self.room.members.add(late)
        self.client.force_login(late)
        self.client.post(reverse("pact_action", args=[self.p.pk, "join"]))
        self.assertFalse(self.p.players.filter(user=late).exists())

    def test_bet_needs_pin(self):
        self.client.force_login(self.a)
        data = {"stake": 100, "min_minutes": 30, "days": 5, "start": timezone.localdate() + timedelta(days=1)}
        self.client.post(reverse("new_pact", args=[self.room.pk]), data)
        self.assertEqual(self.room.pacts.count(), 1)
        self.a.set_pin("1234")
        self.a.save()
        self.client.post(reverse("new_pact", args=[self.room.pk]), data)
        self.assertEqual(self.room.pacts.count(), 2)

    def test_report(self):
        t = timezone.localdate()
        r = month_report(self.room, t.year, t.month)
        self.assertEqual(len(r["rows"]), 3)


class LoginTests(TestCase):
    def go(self, **k):
        self.client.logout()
        return self.client.post("/", {"name": "Test Student", "reg": "cpe/1/2024", **k})

    def test_join_then_return(self):
        self.assertRedirects(self.go(), "/home/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/home/"), "/welcome/")
        self.client.post("/welcome/", {"hours": 1, "minutes": 30})
        self.assertEqual(self.client.get("/home/").status_code, 200)
        self.assertEqual(User.objects.get().goal_minutes, 90)
        self.go(name="test  student", reg=" CPE/1/2024 ")
        self.assertEqual(User.objects.count(), 1)
        self.assertContains(self.go(name="Imposter"), "different name")

    def test_pin_and_lockout(self):
        self.go()
        u = User.objects.get()
        u.set_pin("4321")
        u.save()
        self.assertContains(self.go(), "has a PIN")
        self.assertEqual(self.go(pin="4321").status_code, 302)
        for _ in range(6):
            self.go(pin="0000")
        self.assertContains(self.go(pin="4321"), "Too many wrong tries")

    def test_invite_link_survives_signup(self):
        r = Room.objects.create(name="R")
        url = reverse("join_room", args=[r.code])
        self.assertRedirects(self.go(next=url), url, fetch_redirect_response=False)
        self.client.get(url)
        self.assertRedirects(self.client.post("/welcome/", {"hours": 1, "minutes": 0}), url)
        self.assertEqual(self.go(next="https://evil.example/").url, "/home/")


@override_settings(MEDIA_ROOT=MEDIA)
class SiteTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.u, self.friend = student("REAL/9", "Test Student"), student("SECRET/1", "Friend One")
        self.stranger = student("SECRET/2", "Stranger Two")
        self.c = Course.objects.get(code="CPE 324")
        self.u.courses.set(Course.objects.all())
        self.room = Room.objects.create(name="R", owner=self.friend)
        self.room.members.set([self.u, self.friend])
        self.m = Material.objects.create(course=self.c, title="Diffusion", uploader=self.friend)
        MaterialFile.objects.create(material=self.m, mime="application/pdf", file=SimpleUploadedFile("a.pdf", b"%PDF-1.4 a"))
        Question.objects.create(course=self.c, text="Q?", a="1", b="2", correct="b")
        self.client.force_login(self.u)

    def test_every_page_loads(self):
        c, other = self.c, self.friend
        for name, args in [("home", []), ("units", []), ("unit", [c.pk]), ("quiz", [c.pk]), ("add_question", [c.pk]),
                           ("library", []), ("upload", []), ("read", [c.materials.first().pk]), ("people", []),
                           ("person", [other.pk]), ("rooms", []), ("room", [self.room.pk]), ("report", [self.room.pk]),
                           ("shop", []), ("profile", []), ("manifest", [])]:
            r = self.client.get(reverse(name, args=args))
            self.assertEqual(r.status_code, 200, name)
            self.assertNotContains(r, "SECRET/", msg_prefix=name)  # reg numbers never leak

    def test_home_counts_all_room_members(self):
        self.assertContains(self.client.get(reverse("home")), "2 members")

    def post(self, files, code="cpe324", title="", json=False, **k):
        return self.client.post(reverse("upload"), {"code": code, "course_title": title, "files": files, **k},
                                headers={"accept": "application/json"} if json else {})

    def test_many_files_one_shelf(self):
        pdf = lambda n: SimpleUploadedFile(f"{n}.pdf", b"%PDF-1.4 " + n.encode())  # noqa: E731
        self.assertEqual(self.post([pdf("Week_1"), pdf("Week 2"), pdf("2024 exam")], titles=["", "Absorption", "Main 2024"],
                                   kinds=["notes", "bogus", "paper"]).status_code, 302)
        self.assertEqual(sorted(self.c.materials.values_list("title", "kind")),
                         [("Absorption", "notes"), ("Diffusion", "notes"), ("Main 2024", "paper"), ("Week 1", "notes")])
        again = self.post([pdf("Week_1"), pdf("Week 9")], json=True).json()
        self.assertEqual((again["added"], again["skipped"]), (["Week 9"], ["Week 1"]))

    def test_new_course_opens_a_shelf(self):
        f = lambda: SimpleUploadedFile("a.pdf", b"%PDF-1.4 zz")  # noqa: E731
        self.assertContains(self.post(f(), code="CPE 400"), "Add its title too")
        self.assertEqual(self.post(f(), code="nonsense", title="X", json=True).status_code, 400)
        self.post(f(), code=" cpe-400 ", title="HEAT TRANSFER")
        c = Course.objects.get(code="CPE 400")
        self.assertEqual((c.title, c.materials.count(), self.u.courses.filter(pk=c.pk).exists()), ("Heat Transfer", 1, True))
        self.post(SimpleUploadedFile("b.pdf", b"%PDF-1.4 yy"), code="CPE400", title="Something Else")
        self.assertEqual(Course.objects.filter(code="CPE 400").values_list("title", flat=True).get(), "Heat Transfer")
        self.assertContains(self.client.get(reverse("library"), {"q": "cpe400"}), "2 found")

    def test_photos_joined_or_not(self):
        png = lambda n: SimpleUploadedFile(f"{n}.png", b"\x89PNG\r\n\x1a\n" + n.encode())  # noqa: E731
        self.post([png("p1"), png("p2")], titles=["2023 paper", ""], join="1")
        self.assertEqual(Material.objects.get(title="2023 paper").files.count(), 2)
        self.post([png("x1"), png("x2")])
        self.assertEqual(Material.objects.filter(title__in=["x1", "x2"]).count(), 2)

    def test_upload_checks_the_bytes(self):
        self.assertEqual(self.post(SimpleUploadedFile("x.pdf", b"<script>alert(1)</script>"), json=True).status_code, 400)
        url = reverse("material_file", args=[self.m.files.first().pk])
        self.assertEqual(self.client.get(url)["Content-Type"], "application/pdf")
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def fake_office(self, inner):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr(inner, "<x/>")
        return SimpleUploadedFile("Lecture.pptx", b.getvalue())

    def test_powerpoint_is_stored_as_pdf_once(self):
        with patch("study.views.to_pdf", return_value=SimpleUploadedFile("o.pdf", b"%PDF-1.4 slides")) as conv:
            self.post(self.fake_office("ppt/presentation.xml"), json=True)
            r = self.post(self.fake_office("ppt/presentation.xml"), json=True).json()
        self.assertEqual((conv.call_count, r["skipped"]), (1, ["Lecture"]))
        f = Material.objects.get(title="Lecture").files.get()
        self.assertEqual((f.mime, f.file.name[-4:]), ("application/pdf", ".pdf"))

    def test_reposting_refreshes_an_old_conversion(self):
        slides = lambda: self.fake_office("ppt/presentation.xml")  # noqa: E731
        with patch("study.views.to_pdf", side_effect=lambda f, k: SimpleUploadedFile("o.pdf", b"%PDF-1.4 new")):
            self.post(slides(), json=True)
            old = MaterialFile.objects.get(material__title="Lecture")
            MaterialFile.objects.filter(pk=old.pk).update(converter=0)
            r = self.post(slides(), json=True).json()
            again = self.post(slides(), json=True).json()
        self.assertEqual((r["added"], r["updated"], again["skipped"]), ([], ["Lecture"], ["Lecture"]))
        new = MaterialFile.objects.get(material__title="Lecture")
        self.assertNotEqual(new.pk, old.pk)
        self.assertFalse(old.file.storage.exists(old.file.name))

    def test_failed_conversion_leaves_nothing(self):
        with patch("study.views.to_pdf", side_effect=ConversionError("nope")):
            r = self.post(self.fake_office("ppt/presentation.xml"), code="CPE 999", title="New", json=True)
        self.assertEqual((r.status_code, r.json()["error"]), (422, "nope"))
        self.assertFalse(Course.objects.filter(code="CPE 999").exists())

    def test_other_zips_and_locked_files_refused(self):
        self.assertEqual(self.post(self.fake_office("xl/workbook.xml"), json=True).status_code, 400)
        ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "EncryptedPackage".encode("utf-16-le")
        self.assertIn("password", self.post(SimpleUploadedFile("a.pptx", ole), json=True).json()["error"])

    @unittest.skipUnless(find_soffice(), "LibreOffice is not installed")
    def test_real_conversion(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
            z.writestr("META-INF/manifest.xml", '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
            z.writestr("content.xml", '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:text><text:p>Hello</text:p></office:text></office:body></office:document-content>')
        self.assertEqual(self.post(SimpleUploadedFile("n.odt", b.getvalue()), json=True).json()["added"], ["n"])
        with MaterialFile.objects.get(material__title="n").file.open() as f:
            self.assertTrue(f.read(5) == b"%PDF-")

    def test_codes_and_titles(self):
        for x in ("cpe312", "CPE-312", " Cpe  312 ", "CPE 312:"):
            self.assertEqual(clean_code(x), "CPE 312")
        self.assertEqual(clean_title("SCIENCE OF MATERIALS II"), "Science of Materials II")
        self.assertEqual(clean_title("pH Control"), "pH Control")

    def test_health(self):
        self.assertEqual(self.client.get("/healthz", headers={"host": "healthcheck.railway.app"}).content, b"ok")

    def test_progress_is_private_outside_rooms(self):
        hit(self.stranger, 0, minutes=77)
        User.objects.filter(pk=self.stranger.pk).update(streak=43, streak_date=timezone.localdate(), coins=0)
        page = self.client.get(reverse("people"))
        self.assertContains(page, "Stranger Two")
        self.assertNotContains(page, "1h 17m")
        self.assertNotContains(page, "🔥 43")
        url, pay = reverse("person", args=[self.stranger.pk]), reverse("peek", args=[self.stranger.pk])
        for _ in range(12):  # whatever Korongo says, it gives nothing away
            r = self.client.get(url)
            self.assertTemplateUsed(r, "accounts/locked.html")
            self.assertNotContains(r, "1h 17m")
            self.assertNotContains(r, "🔥 43")
        self.assertContains(self.client.get(reverse("person", args=[self.friend.pk])), "Nudge")  # roommates are free

        User.objects.filter(pk=self.u.pk).update(coins=99)
        self.client.post(pay)
        self.assertTemplateUsed(self.client.get(url), "accounts/locked.html")
        User.objects.filter(pk=self.u.pk).update(coins=250)
        self.client.post(pay)
        self.client.post(pay)  # a double tap is charged once
        self.u.refresh_from_db()
        self.assertEqual(self.u.coins, 150)
        self.assertContains(self.client.get(url), "1h 17m")
        self.u.peeks.update(date=timezone.localdate() - timedelta(days=1))
        self.assertTemplateUsed(self.client.get(url), "accounts/locked.html")

    def test_online_and_last_seen_only_for_roommates(self):
        seen = lambda u, **ago: User.objects.filter(pk=u.pk).update(last_seen_at=NOW() - timedelta(**ago))  # noqa: E731
        room, people = reverse("room", args=[self.room.pk]), reverse("people")
        User.objects.filter(pk=self.friend.pk).update(here_until=NOW() + timedelta(seconds=40))
        for url in (room, people, reverse("person", args=[self.friend.pk])):
            self.assertContains(self.client.get(url), ">online<")
        User.objects.filter(pk=self.friend.pk).update(here_until=None)
        seen(self.friend, minutes=12)
        for url in (room, people, reverse("person", args=[self.friend.pk])):
            self.assertContains(self.client.get(url), "last seen 12 min ago")
        # Paying to peek shows progress, not when someone was online.
        seen(self.stranger, minutes=7)
        User.objects.filter(pk=self.u.pk).update(coins=200)
        self.client.post(reverse("peek", args=[self.stranger.pk]))
        for url in (people, reverse("person", args=[self.stranger.pk])):
            self.assertNotContains(self.client.get(url), "7 min ago")

    def test_online_only_while_the_app_is_on_screen(self):
        me = lambda: User.objects.get(pk=self.u.pk)  # noqa: E731
        ping = lambda **d: self.client.post(reverse("ping"), d)  # noqa: E731
        self.client.get(reverse("home"))
        self.assertFalse(me().online)  # loading data is not the same as having it on screen
        self.assertEqual(ping(tab="phone").status_code, 204)
        self.assertTrue(me().online)
        ping(tab="phone", away="1")
        self.assertFalse(me().online)
        self.assertEqual(me().last_seen, "last seen just now")
        ping(tab="old")
        ping(tab="new")
        ping(tab="old", away="1")  # a late goodbye from the page before
        self.assertTrue(me().online)
        User.objects.filter(pk=self.u.pk).update(here_until=NOW() - timedelta(seconds=1))  # battery died
        self.assertFalse(me().online)

    def test_lines_do_not_repeat(self):
        words = dict.fromkeys("name left goal streak day gone unit days them price short a b ran score total".split(), "x")
        for bucket, lines in LINES.items():
            s, heard = {}, []
            for _ in range(3 * len(lines)):
                heard.append(say(s, bucket, **words)["text"])
            self.assertEqual(len(set(heard[:len(lines)])), len(lines), bucket)
            self.assertTrue(all(a != b for a, b in zip(heard, heard[1:])), bucket)

    def test_replace_my_older_post(self):
        pdf = lambda b: SimpleUploadedFile("diffusion.pdf", b"%PDF-1.4 " + b)  # noqa: E731
        self.post(pdf(b"x"), json=True, replace="1")  # the friend has that title, but it isn't mine to replace
        self.assertEqual(self.c.materials.count(), 2)
        mine = self.u.materials.get()
        old = mine.files.get()
        self.assertEqual(self.post(pdf(b"better"), json=True, replace="1").json()["updated"], ["diffusion"])
        self.assertNotEqual(mine.files.get().pk, old.pk)
        self.assertFalse(old.file.storage.exists(old.file.name))
        self.post(pdf(b"third"), json=True)  # without the tick, nothing is replaced
        self.assertEqual(self.u.materials.count(), 2)

    def test_only_the_poster_can_delete(self):
        url = reverse("material_action", args=[self.m.pk, "delete"])
        self.assertNotContains(self.client.get(reverse("my_posts")), "Diffusion")
        self.client.post(url)
        self.assertTrue(Material.objects.filter(pk=self.m.pk).exists())
        self.client.force_login(self.friend)
        self.assertContains(self.client.get(reverse("my_posts")), "Diffusion")
        f = self.m.files.get().file
        self.assertRedirects(self.client.post(url, {"back": "mine"}), reverse("my_posts"))
        self.assertFalse(Material.objects.filter(pk=self.m.pk).exists())
        self.assertFalse(f.storage.exists(f.name))
        r = self.post(SimpleUploadedFile("a.pdf", b"%PDF-1.4 a"), json=True).json()  # the same file is welcome again
        self.assertEqual(r["added"], ["a"])

    def test_three_reports_hide(self):
        m = Material.objects.first()
        for i in range(3):
            self.client.force_login(student(f"R{i}", "Rep"))
            self.client.post(reverse("material_action", args=[m.pk, "report"]))
        self.assertEqual(self.client.get(reverse("read", args=[m.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("material_file", args=[m.files.first().pk])).status_code, 404)

    def test_quiz_nudge_shop(self):
        q = self.c.questions.first()
        r = self.client.post(reverse("answer", args=[q.pk]), {"pick": q.correct}).json()
        self.assertTrue(r["ok"])
        to = self.room.members.exclude(pk=self.u.pk).first()
        for _ in range(2):
            self.client.post(reverse("nudge", args=[to.pk]), {"text": "anything rude"})
        self.assertEqual(to.nudges_in.count(), 1)
        self.assertNotEqual(to.nudges_in.get().text, "anything rude")
        stranger = self.stranger
        self.assertEqual(self.client.post(reverse("nudge", args=[stranger.pk])).status_code, 404)
        User.objects.filter(pk=self.u.pk).update(coins=100)
        self.client.post(reverse("shop"), {"item": "shades"})
        self.client.post(reverse("shop"), {"item": "crown"})
        self.u.refresh_from_db()
        self.assertEqual((self.u.coins < 60, self.u.hat, self.u.owned), (True, "shades", ["shades"]))

    def test_outsider_cannot_see_room(self):
        self.client.force_login(student("OUT", "Out"))
        self.assertEqual(self.client.get(reverse("room", args=[self.room.pk])).status_code, 404)

    def test_admin_upload(self):
        self.client.force_login(User.objects.create_superuser("BOSS", password="x", onboarded=True))
        c = Course.objects.first()
        r = self.client.post("/admin/study/material/add/", {
            "course": c.pk, "title": "From admin", "kind": "notes", "order": 1, "files-TOTAL_FORMS": 1, "files-INITIAL_FORMS": 0,
            "files-0-order": 0, "files-0-file": SimpleUploadedFile("a.pdf", b"%PDF-1.4 x")})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Material.objects.get(title="From admin").files.get().mime, "application/pdf")
        for p in ("accounts/user/", "study/material/", "study/daylog/", "rooms/pact/", "rooms/room/", "study/question/"):
            self.assertEqual(self.client.get("/admin/" + p).status_code, 200, p)


class MigrationTests(TransactionTestCase):
    def test_sample_content_is_removed_and_real_courses_added(self):
        ex = MigrationExecutor(connection)
        latest = ex.loader.graph.leaf_nodes()
        ex.migrate([("study", "0002_courses_by_code"), ("accounts", "0003_courses_by_code"), ("rooms", "0001_initial")])
        apps = ex.loader.project_state([("study", "0002_courses_by_code"), ("accounts", "0003_courses_by_code")]).apps
        U, C = apps.get_model("accounts", "User"), apps.get_model("study", "Course")
        C.objects.all().delete()
        U.objects.create(username="REAL")
        fake = U.objects.create(username="DEMO/001")
        c = C.objects.create(code="SMA 2101", title="Old")
        apps.get_model("study", "Material").objects.create(course=c, title="Old notes", uploader=fake)
        ex = MigrationExecutor(connection)
        ex.migrate(latest)
        self.assertEqual(list(User.objects.values_list("username", flat=True)), ["REAL"])
        self.assertEqual(list(Course.objects.values_list("code", flat=True)), ["CPE 312", "CPE 315", "CPE 324"])
        self.assertFalse(Material.objects.exists())


OWNER = dict(OWNER_REG="BOSS/1/25", OWNER_FIRST_PASSWORD=make_password("first-pass-9"))


class DeployTests(TransactionTestCase):
    @override_settings(**OWNER)
    def test_prepare_deploy_sets_up_the_owner_once(self):
        u = student("BOSS/1/25", "Real Me", xp=500)
        with patch("sys.stdout"):
            call_command("prepare_deploy")
            u.refresh_from_db()
            self.assertEqual((u.is_superuser, u.check_password("first-pass-9"), u.xp, u.name), (True, True, 500, "Real Me"))
            u.set_password("changed-later-1")
            u.save()
            call_command("prepare_deploy")
            u.refresh_from_db()
            self.assertTrue(u.check_password("changed-later-1"))  # a deploy never brings the first one back
            with patch.dict("os.environ", RESET_ADMIN_PASSWORD="forgot-it-22"):
                call_command("prepare_deploy")
        u.refresh_from_db()
        self.assertTrue(u.check_password("forgot-it-22"))


def formula(wrap=None):
    """u = a / (8 mu), as Equation Editor stores it. wrap adds the extra scaling PowerPoint puts in when it re-saves."""
    def rec(f, *w, raw=b""):
        d = struct.pack(f"<{len(w)}h", *w) + raw
        return struct.pack("<IH", 3 + len(d) // 2, f) + d

    w, h = 2000, 900
    b = [rec(0x20B, 0, 0), rec(0x20C, h, w) if not wrap else rec(0x20C, h * 2, w * 2), rec(0x12E, 24)]
    if wrap:
        (xn, xd), (yn, yd) = wrap
        b += [rec(0x1E), rec(0x412, yd, yn, xd, xn), rec(0x20C, h, w)]
    b += [rec(0x2FA, 0, 16, 0, raw=b"\0" * 4), rec(0x12D, 0), rec(0x214, 460, 700), rec(0x213, 460, 1300)]
    for x, y, t, name, cs in ((30, 560, b"u ", b"Times New Roman\0", 0), (900, 330, b"a ", b"Times New Roman\0", 0),
                              (740, 820, b"8 ", b"Times New Roman\0", 0), (940, 820, b"m ", b"Symbol\0\0", 2)):
        b += [rec(0x2FB, raw=struct.pack("<5h8B", -384, 0, 0, 0, 400, 1, 0, 0, cs, 0, 0, 0, 0) + name), rec(0x12D, 1),
              rec(0xA32, y, x, 2, 0, raw=t), rec(0x1F0, 1)]
    head = struct.pack("<IHhhhhHIH", 0x9AC6CDD7, 0, 0, 0, w, h, 1440, 0, 0)
    return head + struct.pack("<HHHIHIH", 1, 9, 0x300, 0, 2, 0, 0) + b"".join(b) + rec(0)


class FormulaTests(unittest.TestCase):
    def boxes(self, cv):
        return [[f(p[a] for c in cs for p in c) for f in (min, max) for a in (0, 1)] for _, cs in cv.shapes]

    @unittest.skipUnless(find_soffice(), "needs the fonts that come with LibreOffice")
    def test_letters_keep_their_width_when_powerpoint_rescales(self):
        plain = self.boxes(draw_wmf(formula()))
        wrapped = self.boxes(draw_wmf(formula(((2, 1), (2, 1)))))
        self.assertEqual(len(plain), 5)  # four letters and a fraction bar
        half = self.boxes(draw_wmf(formula(((1, 1), (1, 1)))))
        for a, b, c in zip(plain, wrapped, half):
            for u, v, w in zip(a, b, c):
                self.assertAlmostEqual(u, v / 2, places=3)
                self.assertAlmostEqual(u, w, places=3)

    @unittest.skipUnless(find_soffice(), "needs the fonts that come with LibreOffice")
    def test_swapped_inside_the_file_without_fonts(self):
        new = redraw(formula())
        self.assertEqual(new[40:44], b" EMF")
        self.assertEqual(draw_emf(new).letters, 0)  # shapes only, so no font can spoil it
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.pptx"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("ppt/media/image1.wmf", formula())
                z.writestr("ppt/media/image2.wmf", b"junk")
                z.writestr("ppt/presentation.xml", "<x/>")
            self.assertEqual(redraw_formulas(p, "pptx"), 1)
            with zipfile.ZipFile(p) as z:
                self.assertEqual((z.read("ppt/media/image1.wmf")[40:44], z.read("ppt/media/image2.wmf")), (b" EMF", b"junk"))

    def test_broken_files_are_left_alone(self):
        for junk in (b"", b"\xd7\xcd\xc6\x9a", formula()[:90], b"\x01\0\0\0" + b"\xff" * 200):
            redraw(junk)  # must not raise
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.ppt"
            p.write_bytes(b"not a real file")
            with self.assertLogs("study.officefix"):
                self.assertEqual(redraw_formulas(p, "ppt"), 0)
            self.assertEqual(p.read_bytes(), b"not a real file")
        self.assertEqual(SYMBOL[0x6D][0], 0x3BC)


def real_pdf(n):
    from pypdf import PdfWriter
    w, b = PdfWriter(), io.BytesIO()
    for _ in range(n):
        w.add_blank_page(200, 200)
    w.write(b)
    return SimpleUploadedFile("n.pdf", b.getvalue())


TOPICS = "pump valve nozzle turbine boiler condenser orifice weir manometer venturi impeller diffuser throttle compressor".split()


def ai_rows(n=6, start=0):
    return [{"page": i % 5 + 1, "text": f"What is $x$ for the {TOPICS[start + i]}?", "options": ["right", "b", "c", "d"], "correct": 0, "why": "Because."} for i in range(n)]


@override_settings(MEDIA_ROOT=MEDIA, GEMINI_API_KEY="k")
class CheckpointTests(TestCase):
    def setUp(self):
        self.u, self.v = student("U/1", "Uma One"), student("V/1", "Vic Two")
        self.c = Course.objects.get(code="CPE 312")
        self.m = Material.objects.create(course=self.c, title="Head loss", uploader=self.u)
        MaterialFile.objects.create(material=self.m, mime="application/pdf", file=real_pdf(12))
        self.p = MaterialProgress.objects.create(user=self.u, material=self.m)
        self.client.force_login(self.u)

    def check(self, block=0):
        return self.client.post(reverse("checkpoint", args=[self.m.pk, block])).json()

    def answer(self, d, picks):
        for q, right in zip(d["questions"], picks):
            r = self.client.post(reverse("answer", args=[q["id"]]), {"pick": "a" if right else "b", "checkpoint": d["id"]}).json()
        return r["result"]

    def test_blocks_and_page_cutting(self):
        self.assertEqual(pages.blocks(12), [(1, 5), (6, 12)])
        self.assertEqual(pages.blocks(13), [(1, 5), (6, 10), (11, 13)])
        self.assertEqual((pages.blocks(2), pages.blocks(0)), ([(1, 2)], []))
        import base64

        from pypdf import PdfReader
        part = pages.page_parts(self.m, 6, 12)[0]["inlineData"]
        self.assertEqual(len(PdfReader(io.BytesIO(base64.b64decode(part["data"]))).pages), 7)

    def test_only_pages_really_read_count(self):
        t = lambda seen, page, gained: checkpoints.track(self.u, self.m.pk, seen, page, 12, gained)  # noqa: E731
        self.assertEqual(t({"1": 9999, "2": 9999}, 2, 15)["read"], 1)  # the server's clock is the limit
        self.assertNotIn("due", t({"3": 12}, 3, 12))
        t({"2": 12}, 3, 12)
        self.assertEqual(t({"4": 12}, 4, 12).get("due"), None)
        self.assertEqual(t({"6": 3}, 6, 3)["due"], 0)
        Checkpoint.objects.create(user=self.u, material=self.m, block=0)
        self.assertNotIn("due", t({"6": 3}, 6, 3))  # never nags twice about the same pages

    def test_questions_are_made_once_and_shared(self):
        with patch("study.ai.write_questions", return_value=ai_rows()) as w:
            d = self.check()
            self.assertEqual((d["state"], len(d["questions"])), ("ready", 3))
            self.assertNotIn("correct", d["questions"][0])
            self.client.force_login(self.v)
            self.check()
        self.assertEqual(w.call_count, 1)

    def test_fail_then_pass(self):
        with patch("study.ai.write_questions", return_value=ai_rows()):
            d = self.check()
        first = {q["id"] for q in d["questions"]}
        r = self.answer(d, [True, False, False])
        self.assertEqual((r["passed"], r["score"], r["a"], r["b"]), (False, 1, 1, 5))
        self.u.refresh_from_db()
        xp = self.u.xp
        d = self.check()
        self.assertTrue({q["id"] for q in d["questions"]} - first)  # new questions come before old ones
        self.assertTrue(self.answer(d, [True, True, False])["passed"])
        self.u.refresh_from_db()
        self.assertGreaterEqual(self.u.xp - xp, 14)

    def test_an_answer_counts_once(self):
        with patch("study.ai.write_questions", return_value=ai_rows()):
            d = self.check()
        q = d["questions"][0]["id"]
        for pick in ("b", "a"):
            self.client.post(reverse("answer", args=[q]), {"pick": pick, "checkpoint": d["id"]})
        self.assertIs(Checkpoint.objects.get().answers[str(q)], False)

    def test_running_away_is_remembered(self):
        for _ in range(2):
            r = self.client.post(reverse("run_away", args=[self.m.pk, 0])).json()
        self.assertTrue(r["text"])
        self.assertEqual(Checkpoint.objects.get().ran, 2)

    def test_without_ai(self):
        with patch("study.ai.write_questions", side_effect=ai.AIError("quota")):
            self.assertEqual(self.check()["state"], "none")
        with override_settings(GEMINI_API_KEY=""):
            self.assertNotContains(self.client.get(reverse("read", args=[self.m.pk])), "askopen")
            for i in range(3):
                Question.objects.create(course=self.c, text=f"Q{i}?", a="1", b="2", correct="a")
            self.assertEqual(len(self.check()["questions"]), 3)

    def test_two_flags_hide_a_question(self):
        q = Question.objects.create(course=self.c, text="Bad?", a="1", b="2", correct="a", ai=True)
        for u in (self.u, self.u, self.v):
            q.refresh_from_db()
            self.assertFalse(q.hidden)
            self.client.force_login(u)
            self.client.post(reverse("flag_question", args=[q.pk]))
        q.refresh_from_db()
        self.assertTrue(q.hidden)

    def test_ask_has_a_limit_and_a_memory(self):
        url = reverse("ask", args=[self.m.pk])
        with override_settings(ASK_PER_DAY=2), patch("study.ai.ask", return_value="Because $f$.") as a:
            for left in (1, 0):
                self.assertEqual(self.client.post(url, {"q": "why?", "page": 3}).json()["left"], left)
            self.assertEqual(a.call_args.args[2], [("why?", "Because $f$.")])
            self.assertIn("error", self.client.post(url, {"q": "again?", "page": 3}).json())
            self.assertEqual(a.call_count, 2)
        self.assertEqual(len(self.client.get(url).json()["log"]), 2)
        self.client.force_login(self.v)
        self.assertEqual(self.client.get(url).json()["log"], [])  # private to the student
        with patch("study.ai.ask", side_effect=ai.AIError("quota")):
            r = self.client.post(url, {"q": "why?", "page": 3}).json()
        self.assertEqual(r["left"], 15)  # a failed question costs nothing

    def test_next_model_when_one_is_used_up(self):
        import urllib.error
        calls = []

        def post(model, body, timeout):
            calls.append(model)
            if len(calls) < 3:
                raise urllib.error.HTTPError("u", 429 if calls[1:] else 404, "x", {}, io.BytesIO(b"no"))
            return {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": "hi"}]}}]}
        with patch("study.ai._post", post), self.assertLogs("study.ai"):
            self.assertEqual(ai.ask([{"text": "x"}], "s"), "hi")
        self.assertEqual(len(set(calls)), 3)

    def test_formulas_survive_sloppy_json(self):
        raw = r'{"questions":[{"page":1,"text":"Find $\frac{a}{b} \times \mu$ now","options":["1","2","3","4"],"correct":1,"why":"$\beta$"},{"page":1,"text":"Bad one here","options":["1","1","3","4"],"correct":1,"why":""}]}'
        with patch("study.ai.ask", return_value="```json\n" + raw + "\n```"):
            rows = ai.write_questions([], "t")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["text"], rows[0]["why"]), (r"Find $\frac{a}{b} \times \mu$ now", r"$\beta$"))

    def test_room_challenge(self):
        w = student("W/1", "Wes Three")
        out = student("O/1", "Outsider")
        r = Room.objects.create(name="R", owner=self.u)
        r.members.set([self.u, self.v, w])
        with patch("study.ai.write_questions", return_value=ai_rows()):
            res = self.client.post(reverse("new_challenge", args=[r.pk]), {"source": f"m-{self.m.pk}", "count": 5, "hours": 24})
        ch = Challenge.objects.get()
        url = reverse("challenge", args=[ch.pk])
        self.assertRedirects(res, url)
        self.client.force_login(out)
        self.assertEqual(self.client.get(url).status_code, 404)

        def play(user, right):
            self.client.force_login(user)
            self.client.post(url)
            for i, q in enumerate(ch.questions):
                for pick in ("a" if i < right else "b", "a"):  # the second try must not count
                    self.client.post(reverse("challenge_answer", args=[ch.pk, q]), {"pick": pick})
            return self.client.get(url)

        coins = {u.pk: User.objects.get(pk=u.pk).coins for u in (self.u, self.v)}
        self.assertContains(play(self.u, 2), "2/5")
        self.client.force_login(self.v)
        self.assertNotContains(self.client.get(url), "2/5")  # covered until you play
        self.assertContains(self.client.get(reverse("home")), "challenged")
        self.assertContains(play(self.v, 4), "4/5")
        ch.refresh_from_db()
        self.assertFalse(ch.settled)
        Challenge.objects.update(ends=NOW() - timedelta(minutes=1))
        self.client.get(url)
        page = self.client.get(reverse("room", args=[r.pk]))
        self.assertContains(page, "Vic Two wins")
        ch.refresh_from_db()
        self.assertEqual(ch.winner, self.v)
        self.assertGreaterEqual(User.objects.get(pk=self.v.pk).coins - coins[self.v.pk], 20)
        self.client.force_login(w)
        self.assertEqual(self.client.post(reverse("challenge_answer", args=[ch.pk, ch.questions[0]]), {"pick": "a"}).status_code, 409)


class LiveTests(TransactionTestCase):
    def setUp(self):
        self.a, self.b, self.c = student("LA", "Ann One"), student("LB", "Ben Two"), student("LC", "Out Sider")
        self.room = Room.objects.create(name="R", owner=self.a)
        self.room.members.set([self.a, self.b])
        self.client.force_login(self.a)

    def listen(self, user, act, expect=1):
        """Open a socket as user, do something, return what arrives."""
        from asgiref.sync import async_to_sync, sync_to_async
        from channels.testing import WebsocketCommunicator

        from live.consumers import LiveConsumer

        async def go():
            ws = WebsocketCommunicator(LiveConsumer.as_asgi(), "/ws/")
            ws.scope["user"] = user
            self.assertTrue((await ws.connect())[0])
            await sync_to_async(act)()
            got = [await ws.receive_json_from(3) for _ in range(expect)]
            quiet = await ws.receive_nothing(0.1)
            await ws.disconnect()
            return got, quiet
        return async_to_sync(go)()

    def nudge(self):
        return self.client.post(reverse("nudge", args=[self.b.pk]), {"text": "x"})

    def test_nudge_arrives_at_once(self):
        got, _ = self.listen(self.b, self.nudge)
        self.assertEqual((got[0]["t"], got[0]["title"]), ("note", "Ann nudged you"))
        self.client.force_login(self.a)
        self.client.post(reverse("nudge_seen", args=[got[0]["nudge"]]))
        self.assertFalse(self.b.nudges_in.get().seen)  # only the receiver can mark it
        self.client.force_login(self.b)
        self.client.post(reverse("nudge_seen", args=[got[0]["nudge"]]))
        self.assertTrue(self.b.nudges_in.get().seen)

    def test_missed_nudge_waits_for_them(self):
        self.nudge()
        got, _ = self.listen(self.b, lambda: None)
        self.assertEqual(got[0]["title"], "Ann nudged you")

    def test_status_change_reaches_roommates_only(self):
        ping = lambda **d: lambda: self.client.post(reverse("ping"), {"tab": "t", **d})  # noqa: E731
        self.assertEqual(self.listen(self.b, ping())[0], [{"t": "refresh"}])
        self.assertTrue(self.listen(self.b, ping(), 0)[1])  # still online: nothing to say
        self.assertTrue(self.listen(self.c, ping(away="1"), 0)[1])
        User.objects.filter(pk=self.a.pk).update(here_until=NOW() + timedelta(seconds=30), here_tab="t")
        self.assertEqual(self.listen(self.b, ping(away="1"))[0], [{"t": "refresh"}])

    def test_strangers_cannot_connect(self):
        from asgiref.sync import async_to_sync
        from channels.testing import WebsocketCommunicator
        from django.contrib.auth.models import AnonymousUser

        from live.consumers import LiveConsumer

        async def go():
            ws = WebsocketCommunicator(LiveConsumer.as_asgi(), "/ws/")
            ws.scope["user"] = AnonymousUser()
            return (await ws.connect())[0]
        self.assertFalse(async_to_sync(go)())

    def device(self, user, end="https://fcm.googleapis.com/x"):
        self.client.force_login(user)
        return self.client.post(reverse("push_on"), {"device": json.dumps({"endpoint": end, "keys": {"p256dh": "p", "auth": "a"}})})

    def test_phone_gets_it_only_when_the_app_is_closed(self):
        self.assertEqual(self.device(self.b).status_code, 204)
        self.client.force_login(self.a)
        with patch("live.notify._beside") as t:
            self.nudge()
            self.assertEqual(t.call_count, 1)
            self.b.nudges_in.all().delete()
            User.objects.filter(pk=self.b.pk).update(here_until=NOW() + timedelta(seconds=30))
            self.nudge()
            self.assertEqual(t.call_count, 1)

    def test_only_real_push_services(self):
        for bad in ("http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x",
                    "https://fcm.googleapis.com@127.0.0.1/x", "https://127.0.0.1/", "https://fcm.googleapis.com:8080/x"):
            self.assertEqual(self.device(self.b, bad).status_code, 400, bad)
        self.device(self.b)
        self.device(self.a)  # same phone, somebody else logs in
        self.assertEqual((self.b.devices.count(), self.a.devices.count()), (0, 1))
        self.client.post(reverse("push_off"), {"endpoint": "https://fcm.googleapis.com/x"})
        self.assertEqual(self.a.devices.count(), 0)


@override_settings(MEDIA_ROOT=MEDIA)
class ArrangeTests(TestCase):
    def setUp(self):
        self.u = student("AR/1", "Ari One")
        self.c = Course.objects.get(code="CPE 312")
        self.client.force_login(self.u)

    def put(self, *titles, kind="notes"):
        return [Material.objects.create(course=self.c, title=t, kind=kind, uploader=self.u) for t in titles]

    def titles(self):
        return list(self.c.materials.values_list("title", flat=True))

    def test_by_name(self):
        self.put("2022 main exam", "2024 main exam", kind="paper")
        self.put("CPE312 lesson 10", "Zebra", "lec4 - pipes", "CPE 312 Lesson 2", "WEEK_01 intro", "Chapter III", "5. Pumps")
        self.put("CAT 1", kind="cat")
        arrange.by_name(self.c)
        self.assertEqual(self.titles(), ["WEEK_01 intro", "CPE 312 Lesson 2", "Chapter III", "lec4 - pipes", "5. Pumps",
                                         "CPE312 lesson 10", "Zebra", "CAT 1", "2024 main exam", "2022 main exam"])

    def test_upload_is_sorted_even_without_ai(self):
        for n in ("lesson 2", "lesson 1"):
            self.client.post(reverse("upload"), {"code": "cpe312", "files": SimpleUploadedFile(f"{n}.pdf", b"%PDF-1.4 " + n.encode())})
        self.assertEqual(self.titles(), ["lesson 1", "lesson 2"])
        self.assertContains(self.client.get(reverse("unit", args=[self.c.pk])), "Ordered by name")

    @override_settings(GEMINI_API_KEY="k")
    def test_ai_order(self):
        self.put("scan0042", "final FINAL", "doc (3)")
        self.put("2023 exam", kind="paper")
        # by name: "doc (3)", "final FINAL", "scan0042", then the paper
        with patch("study.ai.reading_order", return_value=[(3, "Fluid properties"), (4, "Exam"), (4, "again"), (99, "?"), (1, "Pipe flow")]):
            self.assertTrue(arrange.run(self.c.pk))
        self.assertEqual(self.titles(), ["scan0042", "doc (3)", "final FINAL", "2023 exam"])  # the forgotten one isn't lost, papers stay last
        page = self.client.get(reverse("unit", args=[self.c.pk]))
        self.assertEqual([m.title for m in page.context["mats"]], self.titles())  # what students see, not only what's stored
        self.assertContains(page, "Fluid properties")
        self.assertContains(page, "judged by AI")

    @override_settings(GEMINI_API_KEY="k")
    def test_ai_failure_keeps_the_order(self):
        self.put("lesson 2", "lesson 1")
        arrange.by_name(self.c)
        for bad in ({"side_effect": ai.AIError("quota")}, {"return_value": [(1, "x")] * 5}):
            Course.objects.update(arranging_since=None)
            with patch("study.ai.reading_order", **bad), self.assertLogs("study.arrange"):
                self.assertFalse(arrange.run(self.c.pk))
        self.assertEqual(self.titles(), ["lesson 1", "lesson 2"])
        self.c.refresh_from_db()
        self.assertFalse(arrange.busy(self.c))
        with patch("study.arrange._soon") as s:
            arrange.if_needed(self.c)  # just tried: wait before using more quota
        self.assertFalse(s.called)

    @override_settings(GEMINI_API_KEY="k")
    def test_admin_order_is_respected(self):
        a, b = self.put("lesson 1", "lesson 2")
        Course.objects.filter(pk=self.c.pk).update(auto_order=False, arranged_at=NOW() - timedelta(days=1))
        Material.objects.filter(pk=b.pk).update(order=1)
        Material.objects.filter(pk=a.pk).update(order=2)
        self.put("lesson 0")
        arrange.changed(self.c)
        self.assertEqual(self.titles(), ["lesson 2", "lesson 1", "lesson 0"])
        self.assertFalse(arrange.run(self.c.pk))

    def test_other_pages_in_a_question(self):
        m = lambda q: pages.mentioned(q, 40, 7)  # noqa: E731
        self.assertEqual(m("compare with page 12 please"), [12])
        self.assertEqual(m("see pages 3-5"), [3, 4, 5])
        self.assertEqual(m("pg. 4 and 6, and page 7, page 99"), [4, 6])
        self.assertEqual(m("why 12 pages? step 3"), [])


THERMO = {
    1: "Thermodynamics\nEnergy and heat transfer basics for students",
    5: "TABLE A–5 Saturated water: Pressure table\nPress. Sat. temp. Specific volume Enthalpy Entropy\n10 45.81 0.001010 191.81",
    6: "Table A-6 Superheated water\nT v u h s\n400 0.30661 2964.9 3273.3",
    12: "Steady flow devices\nTurbine work follows from the energy balance.\nw = h1 - h2 (4.12)",
    35: "Problem 7\nSteam enters a turbine at 3 MPa. Using Table A-6 and Eq. (4.12), find the work.\n"
        "Assume saturated water leaves; see page 5. Superheated enthalpy and entropy are needed. Use the chart in Figure G-1.",
}


def thermo(n=36, printed=0):
    return [THERMO.get(i, f"Ordinary text about topic number {i}\nTable A-6 shows that enthalpy rises.") + (f"\n{i - printed}" if printed else "")
            for i in range(1, n + 1)]


@override_settings(MEDIA_ROOT=MEDIA)
class GoToTests(TestCase):
    def setUp(self):
        self.u = student("GO/1", "Gigi One")
        self.c = Course.objects.get(code="CPE 312")
        self.m = self.doc("Thermo notes", thermo())
        self.client.force_login(self.u)

    def doc(self, title, texts, **k):
        m = Material.objects.create(course=self.c, title=title, uploader=self.u, **k)
        f = MaterialFile.objects.create(material=m, mime="application/pdf", file=real_pdf(max(1, len(texts))), sha=title)
        PageIndex.objects.create(material=m, sig=str(f.pk), state="ready", data=indexer.build(texts))
        return m

    def url(self, m=None):
        return reverse("go_to", args=[(m or self.m).pk])

    def pages(self, r):
        return [(h["page"], h["exact"]) for h in r["hints"]]

    def test_named_table_equation_and_page(self):
        r = self.client.get(self.url(), {"page": 35}).json()
        self.assertEqual(self.pages(r)[:3], [(6, True), (12, True), (5, True)])  # not one of the pages that only talk about Table A-6
        self.assertIn("Superheated", r["hints"][0]["label"])
        self.assertFalse(r["ask"])  # no key

    def test_printed_numbers_differ_from_reader_numbers(self):
        m = self.doc("Shifted", ["Cover", "Contents"] + thermo(36, 0)[:0] + [t + f"\n{i}" for i, t in enumerate(thermo(), 1)])
        r = self.client.get(self.url(m), {"page": 37}).json()
        self.assertEqual(r["shift"], 2)
        self.assertIn((7, True), self.pages(r))  # "see page 5" is reader page 7

    def test_table_in_another_document(self):
        self.doc("Charts", ["Contents", "Figure G-1 Mollier diagram for water"])
        self.doc("Hidden charts", ["Figure G-1 Secret"], hidden=True)
        r = self.client.get(self.url(), {"page": 35}).json()
        hit = next(h for h in r["hints"] if h["doc"])
        self.assertEqual((hit["doc"], hit["page"]), ("Charts", 2))

    def test_search(self):
        r = self.client.get(self.url(), {"page": 1, "q": "superheated water"}).json()
        self.assertEqual(r["hints"][0]["page"], 6)
        self.assertEqual(self.client.get(self.url(), {"q": "zebra"}).json()["hints"], [])

    @override_settings(GEMINI_API_KEY="k")
    def test_ai_is_asked_once_and_checked(self):
        rows = [(0, 6, "Superheated steam table", "You need h1"), (0, 12, "Turbine work", ""), (0, 999, "x", ""), (0, 20, "same page", ""), (3, 1, "no such document", "")]
        self.assertTrue(self.client.get(self.url(), {"page": 20}).json()["ask"])
        with patch("study.ai.suggest_pages", return_value=rows) as s:
            for _ in range(2):
                r = self.client.post(self.url(), {"page": 20}).json()
        self.assertEqual(s.call_count, 1)
        self.assertEqual([h["page"] for h in r["hints"]], [6, 12])
        self.assertIn("0/6: Table A-6 Superheated water", s.call_args.args[3])
        r = self.client.get(self.url(), {"page": 20}).json()
        self.assertEqual((r["ask"], r["hints"][0]["why"]), (False, "You need h1"))
        with override_settings(GOTO_PER_DAY=1), patch("study.ai.suggest_pages") as s:
            self.assertEqual(self.client.post(self.url(), {"page": 21}).json(), {"hints": []})
        self.assertFalse(s.called)
        with patch("study.ai.suggest_pages", side_effect=ai.AIError("quota")):
            self.assertEqual(self.client.post(self.url(), {"page": 22}).json(), {"hints": []})
        self.assertFalse(PageHint.objects.filter(page=22).exists())  # a failure isn't remembered as an answer

    @override_settings(GEMINI_API_KEY="k")
    def test_real_index_and_scan(self):
        m = Material.objects.create(course=self.c, title="Scan", uploader=self.u)
        MaterialFile.objects.create(material=m, mime="application/pdf", file=real_pdf(4))
        with patch("live.notify._beside", side_effect=lambda w: None), patch("study.ai.describe_pages", return_value=[(2, "Table A-4 Saturated water")]) as d:
            ix = goto.ensure(m)
            self.assertEqual(ix.state, "building")
            goto._build(m, goto.signature(m))
        self.assertEqual(d.call_args.args[1], 4)
        ix = PageIndex.objects.get(material=m)
        self.assertEqual((ix.state, ix.data["pages"][1]["c"][0][0]), ("ready", "table a-4"))
        self.assertEqual(goto.ensure(m).state, "ready")
        MaterialFile.objects.create(material=m, mime="application/pdf", file=real_pdf(1))  # a new copy needs a new index
        self.assertEqual(goto.ensure(m).state, "building")

    def test_labels(self):
        self.assertEqual({indexer.key("Table", x) for x in ("A-4", "A–4", "a.4", "A 4")}, {"table a-4"})
        self.assertEqual([indexer.key(k, "3.2") for k in ("Fig.", "Figures", "figure", "Eqn.", "Equation")], ["fig 3-2"] * 3 + ["eq 3-2"] * 2)


@override_settings(MEDIA_ROOT=MEDIA, GEMINI_API_KEY="k")
class FreshQuestionTests(TestCase):
    setUp, check, answer = CheckpointTests.setUp, CheckpointTests.check, CheckpointTests.answer

    def round(self, picks=(True, True, True)):
        d = self.check()
        self.assertEqual(d["state"], "ready", d)
        self.answer(d, picks)
        return {q["text"] for q in d["questions"]}

    def test_never_the_same_question_twice(self):
        got = []
        with patch("study.ai.write_questions", side_effect=[ai_rows(), ai_rows(start=6)]) as w:
            got += self.round() | set()
            got += self.round((True, False, True))
            got += self.round()
            got += self.round()
            self.assertEqual((len(got), len(set(got)), w.call_count), (12, 12, 2))
            k = w.call_args.kwargs
            self.assertEqual((len(k["old"]), len(k["missed"]), k["batch"]), (6, 1, 0))
            self.client.force_login(self.v)  # a classmate gets them all without another call
            more = [t for _ in range(4) for t in self.round()]
            self.assertEqual((len(set(more)), w.call_count), (12, 2))

    def test_next_set_is_written_ahead(self):
        with patch("study.ai.write_questions", side_effect=[ai_rows(), ai_rows(start=6)]) as w, patch("live.notify._beside", side_effect=lambda f: f()), \
                patch("study.checkpoints.connection"):
            with self.captureOnCommitCallbacks(execute=True):
                self.round()
            self.assertEqual(w.call_count, 1)  # not for someone who only does one round
            with self.captureOnCommitCallbacks(execute=True):
                self.round()
            self.assertEqual(w.call_count, 2)
            self.round()
            self.assertEqual(w.call_count, 2)

    def test_copies_are_thrown_away(self):
        def row(text, right="right"):
            return {"page": 1, "text": text, "options": [right, "b", "c", "d"], "correct": 0, "why": ""}
        long = "Water flows at {} m/s in a pipe of diameter 0.1 m. Find the Reynolds number for this flow."
        old = [(long.format(2), "right"), ("Which statement is true?", "Pressure falls")]
        self.assertTrue(checkpoints.repeats(row(long.format(7)), old))
        self.assertFalse(checkpoints.repeats(row("The Reynolds number is 200000 in a 0.1 m pipe. How fast is the water moving?"), old))
        self.assertTrue(checkpoints.repeats(row("Which statement is true?", "Pressure falls"), old))
        self.assertFalse(checkpoints.repeats(row("Which statement is true?", "Velocity rises"), old))
        self.assertFalse(checkpoints.repeats(row("What happens to the head loss if the diameter doubles?"), [("What happens to the head loss if the velocity doubles?", "right")]))

    def test_nothing_new_means_no_repeat_unless_asked(self):
        with patch("study.ai.write_questions", side_effect=[ai_rows(), ai_rows()]):  # the AI only copies itself
            a, b = self.round(), self.round()
            d = self.check()
            self.assertEqual((d["state"], d["had"]), ("none", 6))
            d = self.client.post(reverse("checkpoint", args=[self.m.pk, 0]), {"again": 1}).json()
        self.assertEqual({q["text"] for q in d["questions"]}, a)  # the ones from longest ago
        self.assertFalse(a & b)

    def test_quota_error_and_daily_limit(self):
        with patch("study.ai.write_questions", side_effect=[ai_rows(), ai.AIError("quota"), ai_rows(start=6)]) as w:
            self.round(), self.round()
            self.assertEqual(self.check()["state"], "none")
            self.assertEqual(self.check()["state"], "none")
            self.assertEqual(w.call_count, 2)  # waits a minute before trying again
            PageSet.objects.update(more_at=timezone.now() - timedelta(minutes=2))
            with override_settings(QUIZ_SETS_PER_DAY=0):
                self.assertEqual(self.check()["state"], "limit")
            self.round()
        self.assertEqual((Checkpoint.objects.get().fresh, checkpoints.sets_left(self.u)), (1, 9))

    def test_two_people_at_once(self):
        with patch("study.ai.write_questions", return_value=ai_rows()) as w:
            self.round(), self.round()
            PageSet.objects.update(more="cooking", more_at=timezone.now())
            self.assertEqual((self.check()["state"], w.call_count), ("cooking", 1))

    def test_prompt_asks_for_a_twist(self):
        with patch("study.ai.ask", return_value='{"questions":[]}') as a:
            ai.write_questions([], "t")
            self.assertNotIn("Already asked", a.call_args.args[0][-1]["text"])
            seen = ""
            for n in (0, 1):
                ai.write_questions([], "t", old=["Old one?"], missed=["Missed one?"], batch=n)
                seen += a.call_args.args[0][-1]["text"]
        self.assertTrue(all(x in seen for x in [*ai.ANGLES, "- Old one?", "- Missed one?"]))

    def test_course_quiz_rotates(self):
        for t in TOPICS[:10]:
            Question.objects.create(course=self.c, text=f"{t}?", a="1", b="2", correct="a")
        url = reverse("quiz", args=[self.c.pk])
        one, two, three = ({q.pk for q in self.client.get(url).context["qs"]} for _ in range(3))
        self.assertFalse(one & two)
        self.assertEqual(three, one)


@override_settings(**OWNER)
class OwnerLoginTests(TestCase):
    def go(self, client=None, reg="boss/1/25", name="Whoever", **k):
        return (client or self.client).post("/", {"name": name, "reg": reg, **k})

    def test_password_wall(self):
        old = student("BOSS/1/25", "Real Me", xp=40)
        old.set_pin("1234")
        old.save()
        before = self.client_class()
        before.force_login(old)
        r = self.go(pin="1234", name="Real Me")
        self.assertContains(r, "secured with a password")
        self.assertContains(r, 'name="password"')
        self.assertEqual(before.get("/home/").status_code, 302)  # whoever was in with the PIN is out
        self.assertContains(self.go(password="nope"), "Wrong password")
        self.assertRedirects(self.go(password="first-pass-9"), "/home/")
        old.refresh_from_db()
        self.assertEqual((old.xp, old.is_staff), (40, True))
        self.assertContains(self.client.get("/control/"), "first password")

    def test_others_need_no_password(self):
        r = self.go(reg="CPE/1/24", name="New Kid")
        self.assertRedirects(r, "/home/", fetch_redirect_response=False)
        self.assertFalse(User.objects.get(username="CPE/1/24").is_staff)

    def test_strangers_cannot_lock_the_owner_out(self):
        self.go(password="first-pass-9")
        self.client.post("/logout/")
        thief = self.client_class()
        for _ in range(6):
            self.go(thief, password="guess")
        self.assertContains(self.go(thief, password="first-pass-9"), "Too many wrong tries")
        self.assertEqual(self.go(password="first-pass-9").status_code, 302)

    def test_change_password(self):
        self.go(password="first-pass-9")
        User.objects.update(onboarded=True)
        other = self.client_class()
        self.go(other, password="first-pass-9")
        data = {"do": "password", "old_password": "first-pass-9", "new_password1": "brand-new-77", "new_password2": "brand-new-77"}
        self.assertContains(self.client.post("/control/settings/", {**data, "old_password": "x"}), "incorrectly")
        self.assertRedirects(self.client.post("/control/settings/", data), "/control/settings/")
        self.assertEqual(self.client.get("/control/").status_code, 200)
        self.assertEqual(other.get("/control/").status_code, 302)
        self.client.post("/logout/")
        self.assertContains(self.go(password="first-pass-9"), "Wrong password")

    def test_django_admin_uses_the_same_door(self):
        self.assertRedirects(self.client.get("/admin/", follow=True), "/?next=/admin/")

    def test_signups_closed(self):
        old = student("OLD/1", "Old One")
        Site.now()
        Site.objects.update(signups=False)
        self.assertContains(self.go(reg="NEW/1"), "closed")
        self.assertRedirects(self.go(reg="OLD/1", name=old.name), "/home/")


@override_settings(MEDIA_ROOT=MEDIA, GEMINI_API_KEY="k")
class ControlTests(TestCase):
    def setUp(self):
        self.boss = student("BOSS", "Boss Me", is_staff=True, is_superuser=True)
        self.u, self.v = student("U/1", "Uma One"), student("V/1", "Vic Two")
        self.c = Course.objects.get(code="CPE 312")
        self.u.courses.add(self.c)
        self.client.force_login(self.u)
        p = patch("time.sleep")
        p.start()
        self.addCleanup(p.stop)

    def post(self, title="Tender notice", n=2):
        r = self.client.post(reverse("upload"), {"code": "CPE 312", "files": real_pdf(n), "titles": [title], "kinds": ["notes"]},
                             headers={"accept": "application/json"})
        return r, Material.objects.filter(title=title).first()

    def seen_by(self, who, m):
        self.client.force_login(who)
        page = self.client.get(reverse("read", args=[m.pk])).status_code
        return page, m.title in self.client.get(reverse("unit", args=[self.c.pk])).content.decode()

    def test_junk_is_held_and_only_the_admin_decides(self):
        r, m = self.post()
        self.assertIn("quick look", r.json()["say"])
        self.assertEqual((m.review, m.hidden), ("checking", True))
        self.assertEqual(self.seen_by(self.v, m), (404, False))  # not even while it's being checked
        with patch("study.ai.judge", return_value={1: ("no", "A government tender notice")}):
            review.run()
        m.refresh_from_db()
        self.assertEqual((m.review, m.hidden, m.review_note), ("held", True, "A government tender notice"))
        self.assertEqual(self.seen_by(self.v, m), (404, False))
        self.assertEqual(self.client.post(reverse("control_post", args=[m.pk]), {"do": "approve"}).status_code, 404)
        self.assertEqual(self.seen_by(self.u, m)[0], 200)  # the one who posted it sees that it's waiting
        self.assertContains(self.client.get(reverse("my_posts")), "waiting for the admin")
        self.assertEqual(self.client.post(reverse("control_post", args=[m.pk]), {"do": "approve"}).status_code, 404)
        self.assertEqual(self.seen_by(self.boss, m), (200, False))  # opens for checking, but stays off the admin's own shelves
        self.assertContains(self.client.get(reverse("control_posts")), "government tender")
        self.client.post(reverse("control_post", args=[m.pk]), {"do": "approve"})
        self.assertEqual(self.seen_by(self.v, m), (200, True))
        with patch("study.ai.judge") as j:
            review.run()
        self.assertFalse(j.called)  # the admin's word is final

    def test_study_material_appears_by_itself(self):
        _, m = self.post("Week 1")
        with patch("study.ai.judge", return_value={1: ("study", "Notes")}):
            review.run()
        self.assertEqual(self.seen_by(self.v, m), (200, True))

    def test_unsure_is_visible_and_listed(self):
        _, m = self.post("Hm")
        with patch("study.ai.judge", return_value={1: ("unsure", "Could be a form")}):
            review.run()
        self.assertEqual(self.seen_by(self.v, m), (200, True))
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse("control_posts"), {"tab": "unsure"}), "Could be a form")

    def test_ai_out_does_not_stop_the_class(self):
        for i in range(review.BATCH + 2):
            Material.objects.create(course=self.c, title=f"T{i}", uploader=self.u, hidden=True, review="checking")
        with patch("study.ai.judge", side_effect=ai.AIError("quota")) as j:
            review.run()
            self.assertEqual((j.call_count, Material.objects.filter(hidden=True).count()), (1, 0))
            review.run()
            self.assertEqual(j.call_count, 1)  # not again for half an hour
        Material.objects.update(review_at=NOW() - timedelta(hours=1))
        with patch("study.ai.judge", return_value={1: ("no", "Junk")}):
            review.run()
        self.assertEqual(Material.objects.filter(review="held", hidden=True).count(), 2)  # first of each batch

    def test_a_check_cannot_undo_reports(self):
        _, m = self.post("Leaked exam")
        for i in range(3):
            m.reports.add(student(f"R{i}", "Rep"))
        with patch("study.ai.judge", return_value={1: ("study", "")}):
            review.run()
        m.refresh_from_db()
        self.assertTrue(m.hidden)
        self.assertEqual(review.queue().count(), 1)

    def test_swapping_a_good_post_for_junk_is_checked(self):
        old = Material.objects.create(course=self.c, title="Week 1", uploader=self.u, review="approved")
        MaterialFile.objects.create(material=old, mime="application/pdf", file=real_pdf(1), sha="x")
        self.client.post(reverse("upload"), {"code": "CPE 312", "files": real_pdf(3), "titles": ["Week 1"], "replace": "1"})
        old.refresh_from_db()
        self.assertEqual((old.review, old.hidden), ("checking", True))

    def test_judge_reads_answers_and_samples_whole_documents(self):
        raw = '{"files":[{"file":1,"reason":"Tender  notice","verdict":"no"},{"file":2,"reason":"x","verdict":"maybe"}]}'
        with patch("study.ai.ask", return_value=raw):
            self.assertEqual(ai.judge([]), {1: ("no", "Tender notice")})
        with patch("study.ai.ask", return_value="[]"), self.assertRaises(ai.AIError):
            ai.judge([])
        _, m = self.post("Long", 9)
        texts = [f"text of page {i}" for i in range(9)]
        with patch("study.pages._reader") as rd:
            rd.return_value.pages = [type("P", (), {"extract_text": lambda s, t=t: t})() for t in texts]
            s = pages.sample(m)
        self.assertEqual([x for x in range(9) if f"text of page {x}" in s], [0, 1, 4, 8])

    def test_hold_everything_and_close_posting(self):
        Site.now()
        Site.objects.update(hold_all=True)
        _, m = self.post("A")
        self.assertEqual((m.review, m.hidden), ("held", True))
        Site.objects.update(posting=False)
        r, m = self.post("B", 3)
        self.assertEqual((r.status_code, m), (403, None))
        self.client.force_login(self.boss)
        r, m = self.post("C", 4)
        self.assertEqual((r.status_code, m.review, m.hidden), (200, "approved", False))

    def test_delete_and_warn(self):
        _, m = self.post()
        f = m.files.get().file
        self.client.force_login(self.boss)
        self.client.post(reverse("control_post", args=[m.pk]), {"do": "warn", "text": "No tenders here."})
        self.assertFalse(Material.objects.filter(pk=m.pk).exists() or f.storage.exists(f.name))
        self.client.force_login(self.u)
        self.assertContains(self.client.get("/home/"), "No tenders here.")
        n = Notice.objects.get()
        self.client.force_login(self.v)
        self.client.post(reverse("notice_seen", args=[n.pk]))
        n.refresh_from_db()
        self.assertIsNone(n.seen)  # nobody can press it for them
        self.client.force_login(self.u)
        self.assertRedirects(self.client.post(reverse("notice_seen", args=[n.pk]), {"next": "/library/"}), "/library/")
        self.assertNotContains(self.client.get("/home/"), "No tenders here.")

    def test_bans(self):
        self.client.force_login(self.boss)
        url = reverse("control_student", args=[self.u.pk])
        self.client.post(url, {"do": "ban", "kind": "post", "days": "7", "text": "Spam."})
        self.client.force_login(self.u)
        r, m = self.post()
        self.assertEqual((r.status_code, m), (403, None))
        self.assertIn("Spam.", r.json()["error"])
        self.assertContains(self.client.get(reverse("upload")), "Posting is off")
        self.client.post(reverse("units"), {"code": "XYZ 101", "course_title": "Junk"})
        self.assertFalse(Course.objects.filter(code="XYZ 101").exists())
        self.assertEqual(self.client.get("/home/").status_code, 200)
        User.objects.filter(pk=self.u.pk).update(ban_until=NOW() - timedelta(minutes=1))
        self.assertEqual(self.post()[0].status_code, 200)  # over by itself
        self.client.force_login(self.boss)
        self.client.post(url, {"do": "ban", "kind": "all", "days": "0", "text": "Enough."})
        self.client.force_login(self.u)
        for p in ("/home/", "/library/", "/people/"):
            self.assertContains(self.client.get(p), "Enough.", status_code=403)
        self.assertEqual(self.client.post("/ping/").status_code, 403)
        self.assertEqual(self.client.post("/logout/").status_code, 302)
        self.client.force_login(self.boss)
        self.client.post(url, {"do": "unban"})
        self.client.force_login(self.u)
        self.assertEqual(self.client.get("/home/").status_code, 200)
        self.client.force_login(self.boss)
        self.client.post(reverse("control_student", args=[self.boss.pk]), {"do": "ban", "kind": "all"})
        self.boss.refresh_from_db()
        self.assertEqual(self.boss.ban, "")

    def test_only_the_admin_gets_in(self):
        _, m = self.post()
        q = Question.objects.create(course=self.c, text="Q", a="1", b="2", correct="a")
        gets = ["/control/", "/control/posts/", "/control/students/", f"/control/students/{self.v.pk}/", "/control/settings/"]
        posts = [f"/control/posts/{m.pk}/", f"/control/questions/{q.pk}/", f"/control/students/{self.v.pk}/", "/control/settings/", "/control/announce/"]
        for who in (self.u, None):
            self.client.force_login(who) if who else self.client.logout()
            for p in gets:
                self.assertEqual(self.client.get(p).status_code, 404 if who else 302, p)
            for p in posts:
                self.assertEqual(self.client.post(p, {"do": "delete", "text": "x"}).status_code, 404 if who else 302, p)
        self.assertTrue(Material.objects.filter(pk=m.pk).exists() and Question.objects.filter(pk=q.pk).exists())
        self.client.force_login(self.u)
        self.assertNotContains(self.client.get("/home/"), "/control/")
        self.client.force_login(self.boss)
        q.flags.add(self.u)
        for p in [*gets, "/control/posts/?tab=all&q=uma", "/control/posts/?tab=unsure", f"/control/students/{self.u.pk}/", "/home/", "/me/",
                  *(f"/control/students/?sort={s}" for s in control.SORTS), *(f"/control/students/?group={g}&q=u" for g in control.groups())]:
            self.assertEqual(self.client.get(p).status_code, 200, p)

    def test_who_really_uses_it(self):
        gone, once, never = student("G", "Gone Girl"), student("O", "Once Only"), student("N", "Never Here")
        User.objects.filter(pk__in=[gone.pk, once.pk, never.pk]).update(date_joined=NOW() - timedelta(days=30))
        for d in (12, 11, 10):
            hit(gone, d, 30)
        DayLog.objects.create(user=gone, date=timezone.localdate() - timedelta(days=1), goal_minutes=60, excused=True)  # a sick note isn't a visit
        hit(once, 20, 1)
        hit(self.u, 0, 90)
        names = lambda g: set(control.with_use().filter(control.groups()[g][1]).values_list("display_name", flat=True))  # noqa: E731
        self.assertEqual(names("quiet"), {"Gone Girl"})
        self.assertEqual(names("once"), {"Once Only", "Never Here"})
        self.assertEqual((names("active"), names("studying")), ({"Uma One"}, {"Uma One"}))
        g = control.with_use().get(pk=gone.pk)
        self.assertEqual((g.days, g.studied), (3, 5400))

    def test_announcement(self):
        self.client.force_login(self.boss)
        with patch("live.notify.tell") as t:
            self.client.post("/control/announce/", {"text": "CAT on Friday", "push": "1"})
        self.assertEqual({u.pk for u in t.call_args.args[0]}, {self.u.pk, self.v.pk})
        self.client.force_login(self.v)
        self.assertContains(self.client.get("/home/"), "CAT on Friday")
