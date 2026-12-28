"""Turns PowerPoint and Word files into PDFs with LibreOffice, so everything opens in the reader."""
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile

from .officefix import redraw_formulas

TIMEOUT = 120       # seconds for one file
WAIT = 90           # seconds to queue behind other conversions
MAX_UNPACKED = 600 * 1024 * 1024
VERSION = 2         # raise this when conversion improves: posting a file again then refreshes the old copy
OFFICE = {"pptx", "ppt", "docx", "doc", "odp", "odt"}
_threads = threading.Lock()

# No macros, and no fetching of links that a document points to. Formulas keep the look they had in the
# file (officefix.py redraws them) instead of being rebuilt by LibreOffice Math.
PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Filter/Microsoft/Import"><prop oor:name="MathTypeToMath" oor:op="fuse"><value>false</value></prop></item>
</oor:items>"""


class ConversionError(Exception):
    """The message is shown to the student."""


def office_kind(f):
    """'pptx', 'doc' and so on, judged by the contents. None if it isn't a document we can convert."""
    head = f.read(8)
    f.seek(0)
    kind = None
    if head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(f) as z:
                names = set(z.namelist())
                if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                    kind = None
                elif "ppt/presentation.xml" in names:
                    kind = "pptx"
                elif "word/document.xml" in names:
                    kind = "docx"
                elif "mimetype" in names:
                    with z.open("mimetype") as t:
                        kind = {b"application/vnd.oasis.opendocument.presentation": "odp",
                                b"application/vnd.oasis.opendocument.text": "odt"}.get(t.read(100).strip())
        except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError):
            kind = None
    elif head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # the old binary format, and password-protected new ones
        data = f.read()
        has = lambda s: s.encode("utf-16-le") in data  # noqa: E731
        kind = "locked" if has("EncryptedPackage") else "ppt" if has("PowerPoint Document") else "doc" if has("WordDocument") else None
    f.seek(0)
    return kind


def find_soffice():
    spots = [os.environ.get("SOFFICE_PATH"), shutil.which("soffice"), shutil.which("libreoffice"),
             r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
             "/Applications/LibreOffice.app/Contents/MacOS/soffice"]
    return next((s for s in spots if s and Path(s).exists()), None)


@contextmanager
def _one_at_a_time():
    """LibreOffice is hungry, so the whole server converts one file at a time. Others wait their turn."""
    until = time.monotonic() + WAIT
    busy = ConversionError("Lots of people are posting slides right now. Try this one again in a minute.")
    if not _threads.acquire(timeout=WAIT):
        raise busy
    handle = None
    try:
        try:
            import fcntl
        except ImportError:  # Windows, where only the development server runs
            fcntl = None
        if fcntl:
            handle = open(Path(tempfile.gettempdir()) / "somastreak-convert.lock", "w")
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > until:
                        raise busy from None
                    time.sleep(0.5)
        yield
    finally:
        if handle:
            handle.close()  # also releases the lock
        _threads.release()


def _run(cmd, env):
    p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=os.name == "posix")
    try:
        p.wait(TIMEOUT)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(p.pid, signal.SIGKILL)  # soffice starts children, so stop the whole group
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        p.wait()
        raise ConversionError("That file took too long to convert. Save it as a PDF and post that.") from None


def to_pdf(f, kind):
    """Takes an uploaded Office file, gives back a PDF file."""
    soffice = find_soffice()
    if not soffice:
        raise ConversionError("This server can't convert PowerPoint or Word yet (LibreOffice is not installed). Save it as a PDF first.")
    with _one_at_a_time(), tempfile.TemporaryDirectory(prefix="soma-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        user = tmp / "profile" / "user"
        user.mkdir(parents=True)
        (user / "registrymodifications.xcu").write_text(PROFILE, encoding="utf-8")
        src, out = tmp / f"in.{kind}", tmp / "out"
        with open(src, "wb") as w:
            for chunk in f.chunks():
                w.write(chunk)
        # Only harmless variables are passed on, so a hostile document can't get at the server's keys.
        keep = ("PATH", "LANG", "SYSTEMROOT", "WINDIR", "COMSPEC", "PROGRAMFILES", "APPDATA", "LOCALAPPDATA", "USERPROFILE")
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        env.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
        if os.name == "posix":
            env["HOME"] = str(tmp)

        def convert(source, target):
            _run([soffice, f"-env:UserInstallation={(tmp / 'profile').as_uri()}", "--headless", "--norestore", "--nolockcheck",
                  "--convert-to", target, "--outdir", str(out), str(source)], env)

        if kind == "doc" and "Equation".encode("utf-16-le") in src.read_bytes():
            # Formulas can't be reached inside old Word files, so go through the newer format first.
            convert(src, "docx")
            newer = out / "in.docx"
            if newer.exists() and redraw_formulas(newer, "docx"):
                src = newer
        else:
            redraw_formulas(src, kind)
        convert(src, "pdf")
        pdf = out / "in.pdf"
        data = pdf.read_bytes() if pdf.exists() else b""
    if not data.startswith(b"%PDF-"):
        raise ConversionError("That file wouldn't convert. It may be damaged. Save it as a PDF and post that.")
    if len(data) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise ConversionError(f"The PDF came out over {settings.MAX_UPLOAD_MB} MB. Split the slides and post the parts.")
    return ContentFile(data, name=Path(f.name).stem[:80] + ".pdf")
