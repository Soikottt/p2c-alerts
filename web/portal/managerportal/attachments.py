"""Files attached to a request. Only a few types, checked by their content; they are only ever downloaded, never shown."""
import hashlib
from datetime import timedelta
import io
import os
import re
import zipfile
from dataclasses import dataclass

from django.http import HttpResponse
from django.utils.http import content_disposition_header

MAX_FILES = 3
MAX_BYTES = 2 * 1024 * 1024
TOTAL_MAX = 20                      # files per request, over its whole life
STARTS = {".png": ("image/png", b"\x89PNG\r\n\x1a\n"), ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
          ".jpeg": ("image/jpeg", b"\xff\xd8\xff"), ".pdf": ("application/pdf", b"%PDF-")}
PLAIN = {".txt": "text/plain", ".csv": "text/csv"}
OFFICE = {".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xl/workbook.xml"),
          ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "word/document.xml")}
ALLOWED_WORDS = "PNG, JPG, PDF, TXT, CSV, XLSX or DOCX"


DAILY_BYTES = 40 * 1024 * 1024        # per login and day


class Problem(ValueError):
    pass


@dataclass(frozen=True)
class Attachment:
    name: str
    content_type: str
    data: bytes

    @property
    def sha256(self):
        return hashlib.sha256(self.data).hexdigest()


def safe_name(name):
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = "".join(c for c in name if c.isprintable())
    name = re.sub(r"[^\w .()\[\]-]", "_", name).strip(" .")
    stem, ending = os.path.splitext(name)
    return (stem[:80] or "file") + ending[:10].lower()


def _office(data, needed):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if len(names) > 2000 or "[Content_Types].xml" not in names or needed not in names:
                return False
            lowered = [n.lower() for n in names]
            if any("externallink" in n or "oleobject" in n or "attachedtemplate" in n for n in lowered):
                return False
            if any("vbaproject" in n or "activex" in n or "macrosheets" in n or n.endswith(".bin") and "embeddings" in n
                   for n in lowered):
                return False
            info = archive.getinfo("[Content_Types].xml")
            if info.file_size > 1024 * 1024:
                return False
            return b"macroenabled" not in archive.read(info).lower()
    except Exception:
        return False


def check(name, data):
    name = safe_name(name)
    ending = os.path.splitext(name)[1]
    if not data:
        raise Problem(f"“{name}” is empty.")
    if len(data) > MAX_BYTES:
        raise Problem(f"“{name}” is larger than 2 MB.")
    if ending in STARTS:
        content_type, start = STARTS[ending]
        good = data.startswith(start)
    elif ending in PLAIN:
        content_type = PLAIN[ending]
        try:
            data.decode("utf-8-sig")
            good = b"\x00" not in data
            if good and ending == ".csv" and re.search(r'(?m)(^|[,;\t])[ "]*[=@]', data.decode("utf-8-sig")):
                raise Problem(f"“{name}” has a cell that starts with = or @ (a spreadsheet could run it). Remove it and try again.")
        except UnicodeDecodeError:
            good = False
    elif ending in OFFICE:
        content_type, needed = OFFICE[ending]
        good = _office(data, needed)
    else:
        raise Problem(f"“{name}”: only {ALLOWED_WORDS} files can be attached.")
    if not good:
        raise Problem(f"“{name}” is not a real {ending[1:].upper()} file (or it contains macros), so it was not accepted.")
    return Attachment(name, content_type, data)


def read(uploads):
    uploads = [u for u in uploads if u]
    if len(uploads) > MAX_FILES:
        raise Problem(f"Attach at most {MAX_FILES} files at a time.")
    out = []
    for upload in uploads:
        if upload.size > MAX_BYTES:
            raise Problem(f"“{safe_name(upload.name)}” is larger than 2 MB.")
        out.append(check(upload.name, upload.read(MAX_BYTES + 1)))
    return out


def save(t, request_id, event_id, account_id, files, now):
    have = t.q1("SELECT COUNT(*) AS n FROM manager_request_attachments WHERE request_id=:r", r=request_id)["n"]
    if have + len(files) > TOTAL_MAX:
        raise Problem(f"A request can have at most {TOTAL_MAX} files.")
    used = t.q1("SELECT COALESCE(SUM(size_bytes),0) AS n FROM manager_request_attachments WHERE uploaded_by_account_id=:a "
                "AND created_at > :since", a=account_id, since=now - timedelta(days=1))["n"]
    if used + sum(len(f.data) for f in files) > DAILY_BYTES:
        raise Problem("Too many files were attached today. Please try again tomorrow, or write to the admin.")
    for f in files:
        t.x("INSERT INTO manager_request_attachments (request_id, event_id, file_name, content_type, size_bytes, sha256, data, "
            "uploaded_by_account_id, created_at) VALUES (:r,:e,:n,:c,:s,:h,:d,:a,:at)",
            r=request_id, e=event_id, n=f.name, c=f.content_type, s=len(f.data), h=f.sha256, d=f.data, a=account_id, at=now)


def download(row):
    """A response that makes the browser save the file (never display or run it)."""
    response = HttpResponse(bytes(row["data"]), content_type="application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(True, row["file_name"])
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response
