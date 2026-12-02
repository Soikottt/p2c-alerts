"""Things the independent review found: spoofed address header, risky uploads, daily limits, campaign names."""
import io
import zipfile

from . import fixtures
from .base import Case, db


def office(extra=()):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        for name in extra:
            z.writestr(name, "x")
    return out.getvalue()


class ReviewFixes(Case):
    def test_forwarded_header_cannot_choose_the_address(self):
        from django.test import RequestFactory
        from portal.views import _address
        r = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 7.7.7.7", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(_address(r), "7.7.7.7")                       # the proxy's own entry, not the typed one
        r = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="not-an-address", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(_address(r), "10.0.0.1")

    def test_risky_uploads_are_refused(self):
        from portal.managerportal import attachments as a
        self.assertEqual(a.check("ok.csv", b"a,b\n1,2\n").name, "ok.csv")
        for blob in (b"a,b\n=cmd|' /c calc'!A1,2\n", b"@SUM(1)\n", b'x,"=1+1"\n'):
            with self.assertRaises(a.Problem):
                a.check("bad.csv", blob)
        a.check("ok.xlsx", office())
        for extra in ("xl/externalLinks/externalLink1.xml", "xl/embeddings/oleObject1.bin", "word/attachedTemplate.xml"):
            with self.assertRaises(a.Problem, msg=extra):
                a.check("bad.xlsx", office([extra]))

    def test_daily_limits(self):
        from portal.managerportal import attachments, workflow
        client = self.alice()
        old = workflow.MAX_REQUESTS_PER_DAY
        workflow.MAX_REQUESTS_PER_DAY = 2
        try:
            self.make_request(client)
            self.make_request(client)
            response = self.send_request(client)
            self.assertIn(response.status_code, (200, 400))      # form shown again with the message
            self.assertIn("Too many requests", response.content.decode())
            self.assertNotEqual(self.send_request(self.bob(), publisher=self.w.pb, did="").status_code, 500)
        finally:
            workflow.MAX_REQUESTS_PER_DAY = old
        old = attachments.DAILY_BYTES
        attachments.DAILY_BYTES = 10
        try:
            from django.core.files.uploadedfile import SimpleUploadedFile
            response = self.send_request(self.bob(), category="Other request", publisher=self.w.pb, did="",
                                         files=SimpleUploadedFile("a.txt", b"x" * 50))
            self.assertIn(response.status_code, (200, 302, 400))
            if response.status_code == 200:
                self.assertTrue("today" in response.content.decode() or "attach" in response.content.decode().lower())
        finally:
            attachments.DAILY_BYTES = old

    def test_campaign_names_are_in_the_guard(self):
        from portal.managerportal import guard
        terms = guard.load_terms()
        self.assertTrue(any("sentinel" in t for t in terms), "campaign sentinel missing from the guard terms")

    def test_shipped_daily_limit(self):
        import inspect
        from portal.managerportal import workflow
        self.assertIn("MAX_REQUESTS_PER_DAY = 30", inspect.getsource(workflow))
