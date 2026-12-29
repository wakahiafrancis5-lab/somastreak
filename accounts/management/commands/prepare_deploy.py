"""Runs before the server starts on every deploy. Safe to repeat."""
import os

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from accounts import owner
from study import ai
from study.convert import find_soffice
from study.metafile import Unsupported, _outline


class Command(BaseCommand):
    help = "Migrate, lock tables, check file storage and set up the admin account."

    def handle(self, *args, **options):
        call_command("migrate", interactive=False, verbosity=1)
        self.lock_tables()
        self.check_storage()
        self.stdout.write("PowerPoint and Word converter: " + ("ready" if find_soffice() else "NOT INSTALLED"))
        try:
            _outline(("Times New Roman", False, True), 0x3BC)
            _outline(("Times New Roman", False, False), 0x239B)
            state = "ready"
        except Unsupported:
            state = "NOT READY (Liberation and DejaVu fonts are missing)"
        self.stdout.write(f"Formula drawing: {state}")
        self.stdout.write(f"AI helper: {self.ai_state()}")
        self.owner()

    def ai_state(self):
        if not ai.enabled():
            return "off (no GEMINI_API_KEY)"
        try:
            ai.ask([{"text": "Reply with the word ready."}], "Be brief.", timeout=15)
            return "ready"
        except ai.AIError as e:
            return {"off": "KEY REFUSED. Check GEMINI_API_KEY", "quota": "key works, but today's free quota is used up"}.get(
                e.kind, "no answer right now. The site still works")

    def lock_tables(self):
        """
        Supabase can expose the public schema through its own web API. Row level security with no
        policies shuts that door. Django connects as the table owner, so it is not affected.
        """
        if connection.vendor != "postgresql":
            return
        with connection.cursor() as c:
            c.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                      "WHERE n.nspname = current_schema() AND c.relkind = 'r' AND NOT c.relrowsecurity "
                      "AND pg_get_userbyid(c.relowner) = current_user")
            names = [r[0] for r in c.fetchall()]
            for n in names:
                c.execute(f"ALTER TABLE {connection.ops.quote_name(n)} ENABLE ROW LEVEL SECURITY")
        self.stdout.write(f"Tables locked: {len(names)} new")

    def check_storage(self):
        if not settings.SUPABASE["BUCKET"]:
            return
        try:
            name = default_storage.save("deploy-check.txt", ContentFile(b"ok"))
            default_storage.delete(name)
        except Exception as e:
            raise CommandError(
                f"Can't write to the Supabase bucket '{settings.SUPABASE['BUCKET']}'. Check the bucket name, "
                f"endpoint, region and S3 keys. Details: {e}") from e
        self.stdout.write("File storage works")

    def owner(self):
        u = owner.ensure()
        if not u:
            return
        if new := os.environ.get("RESET_ADMIN_PASSWORD"):  # for a forgotten password. Delete the variable afterwards.
            if not u.check_password(new):
                u.set_password(new)
            u.pin_fails, u.pin_locked_until = 0, None
            u.save(update_fields=["password", "pin_fails", "pin_locked_until"])
            self.stdout.write("Admin password reset. Now delete RESET_ADMIN_PASSWORD from the variables.")
        self.stdout.write("Admin account: ready" + (" (still on its first password, change it in the app)" if owner.first_password(u) else ""))
