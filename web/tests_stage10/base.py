"""Shared helpers of the Stage 10 tests."""
import base64
import html
import io
import re
import unittest
import zipfile
import zlib
from urllib.parse import unquote

from . import fixtures, harness

harness.setup()

from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

import db  # noqa: E402

from portal.managerportal import perms, workflow  # noqa: E402

from portal.managerportal import guard as _guard  # noqa: E402

_guard.TERMS_TTL = 0                       # the tests change buyer and campaign names at once; the shipped value is 120 seconds
workflow.MAX_REQUESTS_PER_DAY = 1000      # the tests send many requests as one login; test_05 checks the real limit

# every page of the manager portal that shows data: url name -> the rights, any of which opens it
PAGES = {"dashboard": ("dashboard",), "publishers": ("publishers",), "calls": ("calls",), "dids": ("dids",),
         "follow_ups": ("followups",), "email_alerts": ("email_alerts", "did_alerts"), "reports": ("analytics",),
         "requests": ("requests_view",), "request_new": ("requests_submit",)}
REPORTS = ("dashboard", "publishers", "calls", "dids", "follow_ups", "email_alerts", "reports")


def readable(blob):
    """Everything a person (or a program) could read out of some bytes: also inside .xlsx files and cookies."""
    if blob[:2] == b"PK":
        out = []
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            for name in archive.namelist():
                out.append(name)
                out.append(archive.read(name).decode("utf-8", "replace"))
        return "\n".join(out)
    return blob.decode("utf-8", "replace")


def cookie_text(value):
    """A signed Django cookie is only signed, not secret: this is what its owner can read in it."""
    out = [value]
    body = value.strip('"').split(":")[0]
    compressed = body.startswith(".")
    body = body.lstrip(".")
    try:
        data = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        out.append((zlib.decompress(data) if compressed else data).decode("utf-8", "replace"))
    except Exception:
        pass
    return "\n".join(out)


def everything(response):
    """Body, headers and cookies of a response as one text."""
    body = b"".join(response.streaming_content) if getattr(response, "streaming", False) else response.content
    parts = [readable(body)]
    parts += [f"{k}: {v}" for k, v in response.headers.items()]
    parts += [cookie_text(morsel.value) for morsel in response.cookies.values()]
    return "\n".join(parts)


def squeeze(text):
    """Lower case letters and digits only, after undoing HTML and URL escapes."""
    return re.sub(r"[^a-z0-9]", "", unquote(html.unescape(text)).lower())


class Case(unittest.TestCase):
    """One fresh database per test class."""
    stage10 = True
    seed = True
    logins = True
    rights = None            # None = every right

    @classmethod
    def setUpClass(cls):
        harness.reset_database(stage10=cls.stage10)
        cls.w = fixtures.seed() if cls.seed else None
        if cls.seed and cls.stage10 and cls.logins:
            fixtures.make_logins(cls.w, cls.rights)

    # ------------------------------------------------------------ clients
    def client_for(self, email=fixtures.ALICE, password=fixtures.PASSWORD_A, csrf=False, address="10.1.1.1"):
        db.x("DELETE FROM manager_login_attempts")
        client = Client(enforce_csrf_checks=False, REMOTE_ADDR=address)
        response = client.post(reverse("manager:login"), {"email": email, "password": password})
        self.assertEqual(response.status_code, 302, "sign-in failed")
        if csrf:
            client.handler.enforce_csrf_checks = True
        return client

    def alice(self, **kw):
        return self.client_for(**kw)

    def bob(self, **kw):
        return self.client_for(fixtures.BOB, fixtures.PASSWORD_B, **kw)

    def staff(self, who=fixtures.ADMIN):
        client = Client()
        response = client.post(reverse("login"), {"name": who[0], "pin": who[1]})
        self.assertEqual(response.status_code, 302, "staff sign-in failed")
        return client

    def admin(self):
        return self.staff(fixtures.ADMIN)

    def worker(self):
        return self.staff(fixtures.WORKER)

    # ------------------------------------------------------------ setting rights and publishers like the admin does
    def set_rights(self, account, rights):
        from portal.managerportal import maccounts
        maccounts.set_permissions(account, set(rights), fixtures.ADMIN[0])

    def all_rights(self, account):
        self.set_rights(account, perms.KEYS)

    def set_publishers(self, account, ids):
        from portal.managerportal import maccounts
        maccounts.set_publishers(account, set(ids), fixtures.ADMIN[0])

    # ------------------------------------------------------------ checks
    def assert_no_secrets(self, response_or_text, where="", typed_words=()):
        text = response_or_text if isinstance(response_or_text, str) else everything(response_or_text)
        packed = squeeze(text)
        for typed in typed_words:
            packed = packed.replace(squeeze(typed), "")
        for word in ("sentinel",):
            if word in packed:
                at = packed.index(word)
                self.fail(f"secret value visible {where}: …{packed[max(0, at - 80):at + 60]}…")

    def assert_status(self, response, status, where=""):
        self.assertEqual(response.status_code, status, f"{where}: got {response.status_code}, wanted {status}")

    def count(self, sql, **values):
        return db.q1(sql, **values)["n"]

    def csrf_token(self, client, url):
        page = client.get(url)
        found = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode())
        self.assertIsNotNone(found, f"no CSRF token on {url}")
        return found.group(1)

    # ------------------------------------------------------------ requests
    def category(self, name):
        return db.q1("SELECT * FROM manager_request_categories WHERE name=:n", n=name)

    def send_request(self, client, category="Pause DID", publisher=None, did=None, values=None, note="Please pause it.",
                     files=None, token=None, step="submit", **extra):
        """Fills the new-request form like a browser does. Returns the response."""
        row = self.category(category)
        publisher = self.w.pa if publisher is None else publisher
        if did is None:
            did = self.w.da1 if row["did_required"] else ""
        if values is None:
            values = {"reason": "Low quality"} if category in ("Pause DID", "Remove DID") else {}
            if category == "Remove DID":
                values["confirm"] = "1"
        data = {"category": row["id"], "publisher": publisher or "", "did": did or "", "version": row["version"],
                "note": note, "step": step, "token": token or "t" * 8 + __import__("secrets").token_urlsafe(24)}
        data.update({f"f_{k}": v for k, v in values.items()})
        data.update(extra)
        if files:
            data["files"] = files
        return client.post(reverse("manager:request_new"), data)

    def make_request(self, client=None, **kw):
        """A sent request; returns its reference."""
        response = self.send_request(client or self.alice(), **kw)
        self.assertEqual(response.status_code, 302, response.content.decode()[:3000])
        return response.headers["Location"].rstrip("/").split("/")[-1]

    def row(self, reference):
        return db.q1("SELECT * FROM manager_requests WHERE reference=:r", r=reference)

    def act(self, client, reference, action, **post):
        post.setdefault("version", self.row(reference)["version"])
        return client.post(reverse("pa_request_action", args=[reference, action]), post)
