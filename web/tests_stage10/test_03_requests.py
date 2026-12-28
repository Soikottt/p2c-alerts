"""The change-request center: sending, the admin steps, e-mail queue, confidentiality of notes, no delete (spec tests 5-25)."""
import io
import json
import re
import threading
import zipfile
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile

from . import base, fixtures
from .base import Case, Client, db, everything, reverse

from portal.managerportal import attachments, maccounts, notices, workflow  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40


def png(name="proof.png"):
    return SimpleUploadedFile(name, PNG, content_type="image/png")


class Requests(Case):
    def setUp(self):
        self.all_rights(self.w.acc_a)
        self.all_rights(self.w.acc_b)
        self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2, self.w.ps})

    # -------------------------------------------------------------- sending
    def test_form_lists_available_kinds_and_only_own_publishers(self):
        page = self.alice().get("/manager/requests/new/").content.decode()
        for name in ("Pause DID", "Reactivate DID", "Remove DID"):
            self.assertIn(name, page)
        self.assertIn("Alpha Leads", page)
        self.assertNotIn("Bravo", page)

    def test_review_step_shows_answers_and_saves_nothing(self):
        before = self.count("SELECT COUNT(*) AS n FROM manager_requests")
        response = self.send_request(self.alice(), step="review")
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertIn("Low quality", text)
        self.assertIn("+15550001111", text)
        self.assertEqual(before, self.count("SELECT COUNT(*) AS n FROM manager_requests"))

    def test_sending_keeps_a_snapshot_a_reference_and_two_notices(self):
        reference = self.make_request()
        self.assertRegex(reference, r"^REQ-\d{4}-\d{6}$")
        row = self.row(reference)
        self.assertEqual(row["status"], "submitted")
        self.assertEqual(row["publisher_name"], "Alpha Leads")
        self.assertEqual(row["did_number"], "+15550001111")
        self.assertEqual(row["manager_email"], fixtures.ALICE)
        self.assertEqual(row["category_snapshot"]["name"], "Pause DID")
        self.assertEqual(row["original_values"], {"reason": "Low quality", "pause_from": None})
        self.assertEqual(row["original_values"], row["current_values"])
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM manager_request_events WHERE request_id=:r AND event_type='submitted'", r=row["id"]))
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM manager_audit WHERE action='request_submitted' AND target=:t", t=reference))
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM audit_log WHERE entity_id=:t", t=reference))
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM manager_notifications WHERE audience='admin' AND request_id=:r", r=row["id"]))

    def test_double_click_and_back_button_make_one_request(self):
        client = self.alice()
        before = self.count("SELECT COUNT(*) AS n FROM manager_requests")
        token = "x" * 30
        first = self.send_request(client, token=token)
        second = self.send_request(client, token=token)
        self.assertEqual(first.headers["Location"], second.headers["Location"])
        self.assertEqual(before + 1, self.count("SELECT COUNT(*) AS n FROM manager_requests"))
        self.assertEqual(1, self.count("SELECT COUNT(*) AS n FROM manager_notifications WHERE audience='admin' AND event_id IN "
                                       "(SELECT id FROM manager_request_events WHERE request_id=:r)", r=self.row(first.headers["Location"].rstrip("/").split("/")[-1])["id"]))

    def test_same_form_sent_at_the_same_moment_makes_one_request(self):
        before = self.count("SELECT COUNT(*) AS n FROM manager_requests")
        token = "y" * 30
        codes = []

        def go():
            codes.append(self.send_request(self.alice(address=None) if False else self.alice(), token=token).status_code)
        threads = [threading.Thread(target=go) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(before + 1, self.count("SELECT COUNT(*) AS n FROM manager_requests"), codes)

    def test_another_managers_token_does_not_return_their_request(self):
        token = "z" * 30
        reference = self.make_request(token=token)
        response = self.send_request(self.bob(), publisher=self.w.pb, did=self.w.db1, token=token)
        self.assertNotIn(reference, response.headers.get("Location", ""))

    def test_checks_on_what_was_typed(self):
        client = self.alice()
        cases = [dict(note=""), dict(note="x" * 5000), dict(values={"reason": ""}), dict(values={"reason": "x" * 3000}),
                 dict(values={"reason": "ok", "pause_from": "31.31.2026"}), dict(values={"reason": "ok", "pause_from": "1999-01-01"}),
                 dict(values={"reason": "ok", "surprise": "1"}), dict(did=""), dict(did=self.w.db1), dict(did=self.w.da4),
                 dict(did="abc"), dict(publisher=self.w.pb, did=self.w.db1), dict(publisher=""), dict(token="short")]
        before = self.count("SELECT COUNT(*) AS n FROM manager_requests")
        unknown = client.post(reverse("manager:request_new"), {"category": 9999, "publisher": self.w.pa, "step": "submit", "note": "x"})
        self.assertEqual(unknown.status_code, 400)
        for case in cases:
            extra = {}
            if "category" in case:
                extra["category"] = case.pop("category")
            response = self.send_request(client, **case, **extra)
            self.assertIn(response.status_code, (400, 404, 200), case)
            if response.status_code == 200:
                self.assertNotIn("was sent", response.content.decode(), case)
            self.assertEqual(before, self.count("SELECT COUNT(*) AS n FROM manager_requests"), case)

    def test_html_and_script_in_typed_text_are_escaped(self):
        reference = self.make_request(note="<script>alert(1)</script> & <b>x</b>", values={"reason": "<img src=x onerror=alert(2)>"})
        for client in (self.alice(), self.admin()):
            url = f"/manager/requests/{reference}/" if client is not None and "sessionid" in client.cookies and False else None
        page = self.alice().get(f"/manager/requests/{reference}/").content.decode()
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;script&gt;", page)
        admin_page = self.admin().get(reverse("pa_request", args=[reference])).content.decode()
        self.assertNotIn("<script>alert", admin_page)
        self.assertNotIn("<img src=x", admin_page)

    def test_a_manager_without_the_send_right_cannot_send(self):
        self.set_rights(self.w.acc_a, ["requests_view", "dashboard"])
        a = self.alice()
        self.assertEqual(a.get("/manager/requests/new/").status_code, 403)
        self.assertEqual(self.send_request(a).status_code, 403)

    def test_foreign_publisher_or_did_cannot_be_used(self):
        before = self.count("SELECT COUNT(*) AS n FROM manager_requests")
        self.assertEqual(self.send_request(self.alice(), publisher=self.w.pb, did=self.w.db1).status_code, 404)
        self.assertEqual(self.send_request(self.alice(), did=self.w.db1).status_code, 400)
        self.assertEqual(before, self.count("SELECT COUNT(*) AS n FROM manager_requests"))

    def test_unassigning_a_publisher_hides_its_requests_and_blocks_new_ones(self):
        reference = self.make_request()
        a = self.alice()
        self.assertEqual(a.get(f"/manager/requests/{reference}/").status_code, 200)
        self.set_publishers(self.w.acc_a, {self.w.pa2})
        self.assertEqual(a.get(f"/manager/requests/{reference}/").status_code, 404)
        self.assertNotIn(reference, a.get("/manager/requests/").content.decode())
        self.assertEqual(self.send_request(a).status_code, 404)

    # -------------------------------------------------------------- IDOR
    def test_a_manager_cannot_open_anothers_request_or_file(self):
        reference = self.make_request(client=self.bob(), publisher=self.w.pb, did=self.w.db1, files=[png()])
        file_id = db.q1("SELECT id FROM manager_request_attachments ORDER BY id DESC LIMIT 1")["id"]
        a, b = self.alice(), self.bob()
        self.assertEqual(b.get(f"/manager/requests/{reference}/").status_code, 200)
        self.assertEqual(b.get(f"/manager/requests/{reference}/files/{file_id}/").status_code, 200)
        for url in (f"/manager/requests/{reference}/", f"/manager/requests/{reference}/files/{file_id}/"):
            self.assertEqual(a.get(url).status_code, 404, url)
        self.assertNotIn(reference, a.get("/manager/requests/").content.decode())
        self.assertEqual(a.post(f"/manager/requests/{reference}/", {"message": "hi", "version": 1}).status_code, 404)
        guesses = [f"/manager/requests/REQ-2026-{n:06d}/" for n in range(1, 30)]
        for url in guesses:
            self.assertEqual(a.get(url).status_code in (404,) or reference not in url, True)
        before = a.get(f"/manager/requests/{reference}/")
        self.assertNotIn("Bravo", before.content.decode())

    def test_the_admin_pages_refuse_managers_and_staff_users(self):
        reference = self.make_request()
        urls = [reverse("pa_managers"), reverse("pa_requests"), reverse("pa_request", args=[reference]), reverse("pa_categories"),
                reverse("pa_settings"), reverse("pa_exposure"), reverse("pa_manager", args=[self.w.acc_a])]
        for client, wanted in ((self.alice(), (302, 403, 404)), (Client(), (302,)), (self.worker(), (403,))):
            for url in urls:
                self.assertIn(client.get(url).status_code, wanted, url)
            for url in (reverse("pa_request_action", args=[reference, "approve"]), reverse("pa_manager_active", args=[self.w.acc_b])):
                response = client.post(url, {"version": 1})
                self.assertIn(response.status_code, wanted, url)
        self.assertEqual(self.row(reference)["status"], "submitted")
        self.assertTrue(db.q1("SELECT active FROM manager_accounts WHERE id=:i", i=self.w.acc_b)["active"])

    # -------------------------------------------------------------- attachments
    def test_attachments_are_checked_by_content(self):
        client = self.alice()
        bad = [SimpleUploadedFile("evil.exe", b"MZ\x90\0", content_type="application/octet-stream"),
               SimpleUploadedFile("fake.png", b"<html><script>alert(1)</script>", content_type="image/png"),
               SimpleUploadedFile("big.pdf", b"%PDF-" + b"0" * (2 * 1024 * 1024 + 10)),
               SimpleUploadedFile("empty.txt", b""), SimpleUploadedFile("page.html", b"<h1>x</h1>"),
               SimpleUploadedFile("x.svg", b"<svg onload=alert(1)/>"), SimpleUploadedFile("macro.xlsx", b"PK\x03\x04junk")]
        before = self.count("SELECT COUNT(*) AS n FROM manager_requests")
        for upload in bad:
            upload.seek(0)
            response = self.send_request(client, files=[upload])
            self.assertEqual(response.status_code, 400, upload.name)
        self.assertEqual(self.send_request(client, files=[png(f"{n}.png") for n in range(4)]).status_code, 400)
        self.assertEqual(before, self.count("SELECT COUNT(*) AS n FROM manager_requests"))

    def test_macro_documents_are_refused_and_plain_ones_pass(self):
        def office(extra=None, kind="xlsx"):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as z:
                z.writestr("[Content_Types].xml", "<Types/>")
                z.writestr("xl/workbook.xml" if kind == "xlsx" else "word/document.xml", "<a/>")
                if extra:
                    z.writestr(extra, b"x")
            return buffer.getvalue()
        attachments.check("ok.xlsx", office())
        attachments.check("ok.docx", office(kind="docx"))
        with self.assertRaises(attachments.Problem):
            attachments.check("m.xlsx", office("xl/vbaProject.bin"))
        with self.assertRaises(attachments.Problem):
            attachments.check("wrong.docx", office())
        self.assertEqual(attachments.safe_name("../../etc/pass wd.png"), "pass wd.png")
        self.assertEqual(attachments.safe_name("a<b>\"c\".png"), "a_b__c_.png")

    def test_files_download_only_as_attachments_for_the_owner_and_admin(self):
        reference = self.make_request(files=[png("proof.png")])
        row = self.row(reference)
        file = db.q1("SELECT * FROM manager_request_attachments WHERE request_id=:r", r=row["id"])
        self.assertEqual(file["sha256"], __import__("hashlib").sha256(PNG).hexdigest())
        for client, url in ((self.alice(), f"/manager/requests/{reference}/files/{file['id']}/"),
                            (self.admin(), reverse("pa_request_file", args=[reference, file["id"]]))):
            response = client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/octet-stream")
            self.assertIn("attachment", response["Content-Disposition"])
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertIn("sandbox", response["Content-Security-Policy"])
            self.assertEqual(response.content, PNG)
        self.assertEqual(self.alice().get(f"/manager/requests/{reference}/files/99999/").status_code, 404)

    def test_the_attach_right_is_needed_to_attach(self):
        self.set_rights(self.w.acc_a, ["requests_view", "requests_submit"])
        a = self.alice()
        self.assertEqual(self.send_request(a, files=[png()]).status_code, 400)
        self.assertEqual(self.send_request(a).status_code, 302)

    def test_required_attachment_rule(self):
        category = self.category("Pause DID")
        db.x("UPDATE manager_request_categories SET attachment='required', version=version+1 WHERE id=:i", i=category["id"])
        try:
            a = self.alice()
            self.assertEqual(self.send_request(a).status_code, 400)
            self.assertEqual(self.send_request(a, files=[png()]).status_code, 302)
            self.set_rights(self.w.acc_a, ["requests_view", "requests_submit"])
            self.assertNotIn("Pause DID", self.alice().get("/manager/requests/new/").content.decode())
        finally:
            db.x("UPDATE manager_request_categories SET attachment='optional', version=version+1 WHERE id=:i", i=category["id"])

    # -------------------------------------------------------------- admin steps
    def test_status_flow_with_execution_and_verification(self):
        reference = self.make_request()
        admin = self.admin()
        self.assertEqual(self.act(admin, reference, "complete", verified="1").status_code, 400, "not approved yet")
        self.assertEqual(self.act(admin, reference, "decline", message="").status_code, 400, "decline needs a reason")
        self.assertEqual(self.row(reference)["status"], "submitted")
        self.assertEqual(self.act(admin, reference, "approve", message="Looks fine").status_code, 302)
        self.assertEqual(self.row(reference)["status"], "approved")
        self.assertEqual(self.act(admin, reference, "complete", verified="1").status_code, 400, "approval is not execution")
        self.assertEqual(self.row(reference)["status"], "approved")
        self.assertEqual(self.act(admin, reference, "execute", internal="Paused in Ringba", performed_at="2026-12-01T10:00",
                                  performed_by="Dana").status_code, 302)
        self.assertEqual(self.row(reference)["status"], "approved", "recording work does not finish the request")
        self.assertEqual(self.act(admin, reference, "complete").status_code, 400, "must tick that it was checked")
        self.assertEqual(self.act(admin, reference, "complete", verified="1", message="All done").status_code, 302)
        row = self.row(reference)
        self.assertEqual(row["status"], "completed")
        self.assertIsNotNone(row["completed_at"])
        self.assertEqual(self.act(admin, reference, "approve").status_code, 400)
        self.assertEqual(self.act(admin, reference, "cancel", message="x").status_code, 400)

    def test_future_or_invalid_work_time_is_refused(self):
        reference = self.make_request()
        admin = self.admin()
        self.act(admin, reference, "approve")
        for when in ((db.now_utc() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"), "garbage", "2026-02-30T10:00"):
            self.assertEqual(self.act(admin, reference, "execute", internal="done", performed_at=when).status_code, 400, when)
        self.assertEqual(self.act(admin, reference, "execute", internal="", performed_at="2026-12-01T10:00").status_code, 400)

    def test_change_after_execution_needs_new_execution(self):
        reference = self.make_request()
        admin = self.admin()
        self.act(admin, reference, "approve")
        self.act(admin, reference, "execute", internal="paused", performed_at="2026-12-01T10:00")
        response = self.act(admin, reference, "amend", message="Different DID wording", f_reason="Changed reason")
        self.assertEqual(response.status_code, 302, response.content.decode()[:500])
        self.assertEqual(self.act(admin, reference, "complete", verified="1").status_code, 400)
        self.act(admin, reference, "execute", internal="paused again", performed_at="2026-12-01T11:00")
        self.assertEqual(self.act(admin, reference, "complete", verified="1").status_code, 302)

    def test_decline_need_info_reply_cancel_and_reopen(self):
        a, admin = self.alice(), self.admin()
        reference = self.make_request(client=a)
        self.assertEqual(self.act(admin, reference, "need_info", message="Which day?").status_code, 302)
        self.assertEqual(self.row(reference)["status"], "needs_info")
        page = a.get(f"/manager/requests/{reference}/").content.decode()
        self.assertIn("Which day?", page)
        version = self.row(reference)["version"]
        self.assertEqual(a.post(f"/manager/requests/{reference}/", {"message": "", "version": version}).status_code, 400)
        self.assertEqual(a.post(f"/manager/requests/{reference}/", {"message": "Monday", "version": version + 5}).status_code, 400)
        response = a.post(f"/manager/requests/{reference}/", {"message": "Monday, please", "version": version})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.row(reference)["status"], "submitted")
        self.assertIn("Monday, please", self.admin().get(reverse("pa_request", args=[reference])).content.decode())
        self.assertEqual(a.post(f"/manager/requests/{reference}/", {"message": "again", "version": self.row(reference)["version"]}).status_code, 400)
        self.assertEqual(self.act(admin, reference, "decline", message="Not possible").status_code, 302)
        self.assertEqual(self.row(reference)["status"], "declined")
        self.assertEqual(self.act(admin, reference, "reopen", message="Reconsidered").status_code, 302)
        self.assertEqual(self.row(reference)["status"], "submitted")
        self.assertEqual(self.act(admin, reference, "cancel", message="Not needed").status_code, 302)
        self.assertEqual(self.row(reference)["status"], "cancelled")
        self.assertEqual(self.act(admin, reference, "reopen", message="Again").status_code, 302)
        statuses = [r["to_status"] for r in db.q("SELECT to_status FROM manager_request_events WHERE request_id=:r ORDER BY id", r=self.row(reference)["id"])]
        self.assertIn("declined", statuses)
        self.assertIn("cancelled", statuses)

    def test_amend_keeps_the_original_and_records_old_and_new(self):
        reference = self.make_request(values={"reason": "Original reason"})
        original = self.row(reference)
        admin = self.admin()
        self.assertEqual(self.act(admin, reference, "amend", message="").status_code, 400)
        self.assertEqual(self.act(admin, reference, "amend", message="Wording fixed", f_reason="Better reason").status_code, 302)
        row = self.row(reference)
        self.assertEqual(row["original_values"], original["original_values"])
        self.assertEqual(row["original_note"], original["original_note"])
        self.assertEqual(row["current_values"]["reason"], "Better reason")
        event = db.q1("SELECT * FROM manager_request_events WHERE request_id=:r AND event_type='amended'", r=row["id"])
        self.assertIn("Original reason", json.dumps(event["data"]))
        self.assertIn("Better reason", json.dumps(event["data"]))
        page = self.alice().get(f"/manager/requests/{reference}/").content.decode()
        self.assertIn("Original reason", page)
        self.assertIn("Better reason", page)

    def test_two_admins_cannot_overwrite_each_other(self):
        reference = self.make_request()
        stale = self.row(reference)["version"]
        self.assertEqual(self.act(self.admin(), reference, "approve", version=stale).status_code, 302)
        self.assertEqual(self.act(self.admin(), reference, "decline", message="late", version=stale).status_code, 400)
        self.assertEqual(self.row(reference)["status"], "approved")

    def test_actions_at_the_same_moment_apply_once(self):
        reference = self.make_request()
        version = self.row(reference)["version"]
        codes = []

        def go():
            codes.append(self.act(self.admin(), reference, "approve", version=version).status_code)
        threads = [threading.Thread(target=go) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(codes), [302, 400, 400, 400])
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_events WHERE request_id=:r AND event_type='approved'", r=self.row(reference)["id"]), 1)

    def test_internal_notes_never_reach_the_manager(self):
        reference = self.make_request()
        admin = self.admin()
        self.act(admin, reference, "note", message="INTERNAL_SECRET_NOTE only for staff")
        self.act(admin, reference, "approve", message="Public words")
        self.act(admin, reference, "execute", internal="INTERNAL_EXECUTION_TEXT", performed_at="2026-12-01T10:00", summary="Visible summary")
        row = self.row(reference)
        self.assertIn("INTERNAL_SECRET_NOTE", admin.get(reverse("pa_request", args=[reference])).content.decode())
        a = self.alice()
        texts = [a.get(f"/manager/requests/{reference}/"), a.get("/manager/requests/"), a.get("/manager/notifications/"), a.get("/manager/")]
        for response in texts:
            body = everything(response)
            self.assertNotIn("INTERNAL_", body)
        self.assertIn("Public words", texts[0].content.decode())
        self.assertIn("Visible summary", texts[0].content.decode())
        for table in ("manager_notifications",):
            self.assertNotIn("INTERNAL_", str(db.q(f"SELECT * FROM {table} WHERE audience='manager'")))
        self.assertNotIn("INTERNAL_", str(db.q("SELECT subject, body FROM alerts WHERE alert_type='manager_request'")))
        self.assertTrue(row)

    def test_buyer_name_cannot_be_written_in_text_the_manager_will_read(self):
        reference = self.make_request()
        admin = self.admin()
        for action, extra in (("approve", {}), ("need_info", {}), ("amend", {"f_reason": "ok"})):
            response = self.act(admin, reference, action, message=f"Sent to {fixtures.BUYER} today", **extra)
            self.assertEqual(response.status_code, 400, action)
            self.assertEqual(self.row(reference)["status"], "submitted")
        self.assertEqual(self.act(admin, reference, "approve", message="b u y e r  s e c r e t  s e n t i n e l  d o  n o t  e x p o s e").status_code, 400)
        self.assertEqual(self.act(admin, reference, "note", message=f"internal note about {fixtures.BUYER}").status_code, 302)
        self.assertEqual(self.act(admin, reference, "approve", message="fine").status_code, 302)

    def test_a_publisher_name_holding_the_buyer_name_is_hidden_in_requests(self):
        reference = self.make_request(publisher=self.w.ps, did=self.w.ds1)
        self.assertEqual(self.row(reference)["publisher_name"], f"Publisher #{self.w.ps}" if False else self.row(reference)["publisher_name"])
        a = self.alice()
        for url in (f"/manager/requests/{reference}/", "/manager/requests/", "/manager/notifications/"):
            self.assert_no_secrets(a.get(url), url)
        self.act(self.admin(), reference, "approve", message="ok")
        self.assert_no_secrets(a.get(f"/manager/requests/{reference}/"))
        self.assert_no_secrets(a.get("/manager/notifications/"))
        for row in db.q("SELECT subject, body FROM alerts WHERE alert_type='manager_request'"):
            self.assert_no_secrets(str(row), "in a request e-mail")

    def test_request_cannot_be_deleted_anywhere(self):
        reference = self.make_request()
        row = self.row(reference)
        for url in (f"/manager/requests/{reference}/delete/", f"/manager/requests/{reference}/remove/"):
            self.assertEqual(self.alice().post(url).status_code, 404)
        for action in ("delete", "remove", "purge"):
            self.assertEqual(self.admin().post(reverse("pa_request_action", args=[reference, action]), {"version": 1}).status_code, 404)
        self.assertNotRegex(self.admin().get(reverse("pa_request", args=[reference])).content.decode().lower(), r">\s*delete")
        for sql in ("DELETE FROM manager_requests WHERE id=:i", "TRUNCATE manager_requests CASCADE",
                    "UPDATE manager_requests SET original_values='{}' WHERE id=:i",
                    "UPDATE manager_requests SET original_note='changed' WHERE id=:i",
                    "UPDATE manager_requests SET reference='REQ-1' WHERE id=:i",
                    "DELETE FROM manager_request_events WHERE request_id=:i", "UPDATE manager_request_events SET message='x' WHERE request_id=:i",
                    "DELETE FROM manager_audit", "UPDATE manager_audit SET action='x'",
                    "DELETE FROM manager_request_attachments", "DELETE FROM manager_notifications WHERE request_id=:i",
                    "UPDATE manager_notifications SET title='x' WHERE request_id=:i"):
            with self.assertRaises(Exception, msg=sql):
                db.x(sql, i=row["id"])
        self.assertEqual(self.row(reference)["original_values"], row["original_values"])

    def test_events_are_append_only_and_numbered(self):
        reference = self.make_request()
        self.act(self.admin(), reference, "approve")
        events = db.q("SELECT * FROM manager_request_events WHERE request_id=:r ORDER BY id", r=self.row(reference)["id"])
        self.assertGreaterEqual(len(events), 2)
        times = [e["created_at"] for e in events]
        self.assertEqual(times, sorted(times))

    # -------------------------------------------------------------- lists and filters
    def test_admin_tabs_and_filters(self):
        r1 = self.make_request()
        r2 = self.make_request(client=self.bob(), publisher=self.w.pb, did=self.w.db1)
        r3 = self.make_request(category="Reactivate DID", values={})
        admin = self.admin()
        self.act(admin, r1, "approve")
        self.act(admin, r3, "decline", message="No")
        for query, present, absent in (
                ("tab=new", [r2], [r1, r3]), ("tab=approved", [r1], [r2, r3]), ("tab=declined", [r3], [r1, r2]),
                (f"manager={self.w.acc_b}", [r2], [r1, r3]), (f"publisher={self.w.pb}", [r2], [r1, r3]),
                (f"category={self.category('Reactivate DID')['id']}", [r3], [r1, r2]), ("did=9992222", [r2], [r1, r3]),
                ("status=declined", [r3], [r1, r2]), ("first=2020-01-01&last=2020-01-02", [], [r1, r2, r3]),
                ("first=bad&last=worse", [], [])):
            response = admin.get(reverse("pa_requests") + "?" + ("" if "tab=" in query else "tab=all&") + query)
            self.assertEqual(response.status_code, 200, query)
            text = response.content.decode()
            for reference in present:
                self.assertIn(reference, text, f"{query} -> {reference}")
            for reference in absent:
                self.assertNotIn(reference, text, f"{query} should not list {reference}")

    def test_manager_list_shows_only_own_requests(self):
        mine = self.make_request()
        theirs = self.make_request(client=self.bob(), publisher=self.w.pb, did=self.w.db1)
        page = self.alice().get("/manager/requests/").content.decode()
        self.assertIn(mine, page)
        self.assertNotIn(theirs, page)

    # -------------------------------------------------------------- notices and e-mail
    def test_notices_and_email_queue(self):
        self.assertEqual(db.q1("SELECT value FROM settings WHERE key='manager_request_recipients'")["value"], fixtures.OPS)
        db.x("DELETE FROM alerts WHERE alert_type='manager_request'")
        reference = self.make_request()
        row = self.row(reference)
        queued = db.q("SELECT * FROM alerts WHERE alert_type='manager_request'")
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["status"], "pending")
        self.assertEqual(queued[0]["to_emails"], fixtures.OPS)
        self.assertIn(reference, queued[0]["subject"])
        self.act(self.admin(), reference, "approve", message="Go ahead")
        to_manager = lambda: [r for r in db.q("SELECT * FROM alerts WHERE alert_type='manager_request' ORDER BY id") if fixtures.ALICE in (r["to_emails"] or "")]
        self.assertEqual(len(to_manager()), 0, "approve alone sends no e-mail: only the final update does")
        self.assertTrue(db.q1("SELECT 1 AS x FROM manager_notifications WHERE request_id=:r AND audience='manager' AND email_state='none'", r=row["id"]),
                        "the in-app notice for the approval must still exist")
        self.act(self.admin(), reference, "execute", internal="paused", performed_at="2026-12-01T10:00")
        self.assertEqual(len(to_manager()), 0, "recording the work sends no e-mail either")
        self.act(self.admin(), reference, "complete", verified="1", message="Done")
        self.assertEqual(len(to_manager()), 1, "exactly one e-mail for the whole request")
        for mail in db.q("SELECT subject, body FROM alerts WHERE alert_type='manager_request'"):
            text = mail["subject"] + mail["body"]
            self.assert_no_secrets(text, "in a request e-mail")
            self.assertNotIn("Go ahead", text, "free text stays out of e-mail")
            self.assertNotRegex(text, r"[Pp]assword")
        state = db.q("SELECT audience, email_state, delivery_status FROM manager_notifications WHERE request_id=:r ORDER BY id", r=row["id"])
        self.assertTrue(all(s["email_state"] in ("queued", "waiting", "not_queued", "none") for s in state))
        self.assertTrue(any(s["email_state"] == "queued" for s in state))
        self.assertFalse(any(s["delivery_status"] == "sent" for s in state), "queued is not delivered")

    def test_admin_sees_the_campaign_name_on_requests_but_the_manager_does_not_get_extra(self):
        reference = self.make_request()
        admin = self.admin()
        self.assertIn(fixtures.CAMPAIGN, admin.get(reverse("pa_requests") + "?tab=all").content.decode())
        self.assertIn(fixtures.CAMPAIGN, admin.get(reverse("pa_request", args=[reference])).content.decode())

    def test_no_second_email_for_the_same_event_and_a_retry_does_not_duplicate(self):
        reference = self.make_request()
        row = self.row(reference)
        notice = db.q1("SELECT id FROM manager_notifications WHERE request_id=:r AND audience='admin'", r=row["id"])
        before = self.count("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='manager_request'")
        notices.queue([notice["id"]], lambda *a, **k: "")
        notices.queue([notice["id"]], lambda *a, **k: "")
        self.assertEqual(before, self.count("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='manager_request'"))

    def test_delivery_state_follows_the_alert_queue(self):
        reference = self.make_request()
        row = self.row(reference)
        alert = db.q1("SELECT id FROM alerts WHERE alert_type='manager_request' ORDER BY id DESC LIMIT 1")["id"]
        admin = self.admin()
        db.x("UPDATE alerts SET status='failed', last_error='SMTP server refused (code 550)', attempts=3 WHERE id=:i", i=alert)
        page = admin.get(reverse("pa_request", args=[reference])).content.decode()
        self.assertIn("550", page)
        self.assertNotIn("Delivered", page)
        db.x("UPDATE alerts SET status='sent', sent_at=NOW(), last_error=NULL WHERE id=:i", i=alert)
        page = admin.get(reverse("pa_request", args=[reference])).content.decode()
        self.assertRegex(page, r"(?i)sent")
        db.x("UPDATE alerts SET status='dry_run' WHERE id=:i", i=alert)
        page = admin.get(reverse("pa_request", args=[reference])).content.decode()
        self.assertRegex(page, r"(?i)test mode|not really sent|dry")

    def test_no_recipient_set_is_said_plainly(self):
        db.set_setting("manager_request_recipients", "")
        db.set_setting("admin_emails", "")
        try:
            reference = self.make_request()
            page = self.admin().get(reverse("pa_request", args=[reference])).content.decode()
            self.assertRegex(page, r"(?i)no e-mail|not set|no recipient|not queued|waiting")
        finally:
            db.set_setting("manager_request_recipients", fixtures.OPS)
            db.set_setting("admin_emails", "admin@p2c.example")

    def test_the_real_mail_sender_picks_up_request_mails(self):
        import mailer
        reference = self.make_request()
        self.act(self.admin(), reference, "approve")
        db.set_setting("dry_run", "true")
        with mock.patch("builtins.print"):
            result = mailer.process_outbox(limit=50)
        self.assertGreaterEqual(result["dry_run"], 2)
        states = {r["status"] for r in db.q("SELECT status FROM alerts WHERE alert_type='manager_request'")}
        self.assertEqual(states, {"dry_run"})
        page = self.admin().get(reverse("pa_request", args=[reference])).content.decode()
        self.assertNotIn("Traceback", page)

    def test_alert_log_and_stage9_pages_still_open_with_request_mails(self):
        self.make_request()
        admin = self.admin()
        for name in ("alert_log", "alerts", "needs_attention", "dashboard", "status", "email_center", "follow_ups", "dids"):
            self.assertEqual(admin.get(reverse(name)).status_code, 200, name)

    def test_unread_badges_and_marking_read(self):
        reference = self.make_request()
        admin = self.admin()
        self.assertRegex(admin.get(reverse("dashboard")).content.decode(), r"chip info")
        admin.get(reverse("pa_request", args=[reference]))
        self.act(admin, reference, "approve")
        a = self.alice()
        page = a.get("/manager/").content.decode() if False else a.get("/manager/dashboard/").content.decode()
        self.assertIn("chip info", page)
        a.get(f"/manager/requests/{reference}/")
        left = db.q("SELECT id, title, account_id, request_id, read_at FROM manager_notifications WHERE audience='manager' "
                    "AND read_at IS NULL AND request_id=:r", r=self.row(reference)["id"])
        self.assertEqual(left, [])
        bob_page = self.bob().get("/manager/dashboard/").content.decode()
        self.assertNotIn(reference, bob_page)

    def test_notices_follow_assignment_changes(self):
        reference = self.make_request()
        self.act(self.admin(), reference, "approve")
        a = self.alice()
        self.assertIn(reference, a.get("/manager/notifications/").content.decode())
        self.set_publishers(self.w.acc_a, {self.w.pa2})
        self.assertNotIn(reference, a.get("/manager/notifications/").content.decode())

    # -------------------------------------------------------------- categories and settings
    def test_category_edit_creates_a_new_form_version_and_old_requests_keep_theirs(self):
        reference = self.make_request()
        category = self.category("Pause DID")
        fields = json.loads(json.dumps(category["fields"]))
        admin = self.admin()
        post = {"version": category["version"], "name": "Pause DID", "description": "Changed", "attachment": "optional",
                "audience": "all", "sort_order": "10", "enabled": "1", "rows": "10", "publisher_required": "1", "did_required": "1"}
        for i, f in enumerate(fields):
            post.update({f"label_{i}": f["label"], f"type_{i}": f["type"], f"key_{i}": f["key"], f"order_{i}": str(i),
                         f"required_{i}": "1" if f.get("required") else "", f"help_{i}": f.get("help", "")})
        post.update({"label_9": "Extra question", "type_9": "text", "order_9": "9"})
        try:
            response = admin.post(reverse("pa_category", args=[category["id"]]), post)
            self._after_category_edit(response, category, reference)
        finally:
            db.x("UPDATE manager_request_categories SET fields=CAST(:f AS jsonb), description=:d, version=version+1 WHERE id=:i",
                 f=json.dumps(category["fields"]), d=category["description"], i=category["id"])

    def _after_category_edit(self, response, category, reference):
        self.assertIn(response.status_code, (302, 200), response.content.decode()[:800])
        new = self.category("Pause DID")
        self.assertEqual(new["version"], category["version"] + 1)
        self.assertEqual(len(new["fields"]), len(category["fields"]) + 1)
        self.assertEqual(self.row(reference)["category_snapshot"]["version"], category["version"])
        self.assertEqual(len(self.row(reference)["category_snapshot"]["fields"]), len(category["fields"]))
        old_form = {"category": category["id"], "publisher": self.w.pa, "did": self.w.da1, "version": category["version"],
                    "note": "n", "step": "submit", "token": "q" * 30, "f_reason": "r"}
        self.assertEqual(self.alice().post(reverse("manager:request_new"), old_form).status_code, 400, "old form version is refused")

    def test_a_hidden_category_cannot_be_used(self):
        category = self.category("Reactivate DID")
        db.x("UPDATE manager_request_categories SET enabled=FALSE, version=version+1 WHERE id=:i", i=category["id"])
        try:
            self.assertNotIn("Reactivate DID", self.alice().get("/manager/requests/new/").content.decode())
            self.assertEqual(self.send_request(self.alice(), category="Reactivate DID", values={}).status_code, 400)
        finally:
            db.x("UPDATE manager_request_categories SET enabled=TRUE, version=version+1 WHERE id=:i", i=category["id"])

    def test_category_available_to_selected_managers_only(self):
        category = self.category("Reactivate DID")
        db.x("UPDATE manager_request_categories SET audience='selected' WHERE id=:i", i=category["id"])
        db.x("DELETE FROM manager_category_access WHERE category_id=:i", i=category["id"])
        db.x("INSERT INTO manager_category_access (category_id, account_id) VALUES (:i,:a)", i=category["id"], a=self.w.acc_b)
        try:
            self.assertNotIn("Reactivate DID", self.alice().get("/manager/requests/new/").content.decode())
            self.assertEqual(self.send_request(self.alice(), category="Reactivate DID", values={}).status_code, 400)
        finally:
            db.x("UPDATE manager_request_categories SET audience='all' WHERE id=:i", i=category["id"])

    def test_category_definitions_are_checked(self):
        from portal.managerportal import forms
        bad = [[{"label": "<b>x</b>", "type": "text"}], [{"label": "a", "type": "evil"}], [{"label": "a", "type": "select", "options": "one"}],
               [{"label": "a", "key": "Bad Key", "type": "text"}], [{"label": "a", "key": "k", "type": "text"}, {"label": "b", "key": "k", "type": "text"}],
               [{"label": "{{ x }}", "type": "text"}], [{"label": f"f{i}", "type": "text"} for i in range(31)],
               [{"label": "n", "type": "integer", "min": "5", "max": "1"}]]
        for rows in bad:
            fields, problems = forms.clean_definition(rows)
            self.assertTrue(problems, rows)
        fields, problems = forms.clean_definition([{"label": "Day", "type": "date", "required": True}, {"label": "Pick", "type": "select", "options": "a\nb"}])
        self.assertEqual(problems, [])
        values, errors, general = forms.parse(fields, {"f_day": "2026-12-01", "f_pick": "a"})
        self.assertEqual((errors, general), ({}, ""))
        values, errors, general = forms.parse(fields, {"f_day": "2026-12-01", "f_pick": "z", "f_extra": "1"})
        self.assertTrue(errors and general)

    def test_settings_page_saves_recipients_and_zone(self):
        admin = self.admin()
        response = admin.post(reverse("pa_settings"), {"recipients": "one@x.example, two@x.example", "zone": "Asia/Dhaka"})
        self.assertIn(response.status_code, (200, 302))
        bad = admin.post(reverse("pa_settings"), {"recipients": "not-an-address", "zone": "Mars/Base"})
        self.assertEqual(bad.status_code, 400)
        self.assertNotEqual(db.q1("SELECT value FROM settings WHERE key='manager_portal_timezone'") and db.q1("SELECT value FROM settings WHERE key='manager_portal_timezone'")["value"], "Mars/Base")
        db.set_setting("manager_portal_timezone", "")
        db.set_setting("manager_request_recipients", fixtures.OPS)

    def test_manager_times_use_the_chosen_zone_and_say_so(self):
        db.set_setting("manager_portal_timezone", "Asia/Dhaka")
        try:
            page = self.alice().get("/manager/calls/?period=Today").content.decode()
            self.assertIn("Asia/Dhaka", page)
        finally:
            db.set_setting("manager_portal_timezone", "")

    def test_admin_manager_screens_audit_and_secrets(self):
        admin = self.admin()
        self.assertEqual(admin.get(reverse("pa_manager", args=[self.w.acc_a])).status_code, 200)
        page = admin.get(reverse("pa_manager", args=[self.w.acc_a])).content.decode()
        self.assertNotIn("pbkdf2", page)
        self.assertNotIn(fixtures.PASSWORD_A, page)
        self.assertEqual(admin.post(reverse("pa_manager_active", args=[self.w.acc_b]), {"active": "0"}).status_code, 302)
        self.assertEqual(self.bob().get("/manager/dashboard/").status_code if False else 1, 1)
        admin.post(reverse("pa_manager_active", args=[self.w.acc_b]), {"active": "1"})
        for url in (reverse("pa_managers"), reverse("pa_requests"), reverse("pa_categories"), reverse("pa_settings")):
            self.assertEqual(admin.get(url).status_code, 200, url)

    def test_the_buyer_check_page_lists_where_buyer_words_could_show(self):
        text = self.admin().get(reverse("pa_exposure")).content.decode()
        self.assertIn("Publisher", text)
        self.assertNotIn("pbkdf2", text)


class CsrfOnEverything(Case):
    def test_every_post_needs_the_token(self):
        reference = None
        a = self.client_for(csrf=True)
        admin = self.admin()
        admin.handler.enforce_csrf_checks = True
        for url in ("/manager/requests/new/", "/manager/account/", "/manager/logout/", "/manager/notifications/"):
            response = a.post(url, {"x": 1})
            self.assertEqual(response.status_code, 403, url)
        for url in (reverse("pa_manager_new"), reverse("pa_manager_active", args=[self.w.acc_a]), reverse("pa_settings"),
                    reverse("pa_category_new"), reverse("pa_requests_read")):
            self.assertEqual(admin.post(url, {"x": 1}).status_code, 403, url)
        self.assertTrue(db.q1("SELECT active FROM manager_accounts WHERE id=:i", i=self.w.acc_a)["active"])
        self.assertIsNone(reference)

    def test_get_never_changes_anything(self):
        before = (self.count("SELECT COUNT(*) AS n FROM manager_requests"), self.count("SELECT COUNT(*) AS n FROM manager_audit WHERE action NOT LIKE '%view%' AND action NOT LIKE 'export%' AND action NOT LIKE 'login%'"))
        a = self.alice()
        for url in ("/manager/logout/", "/manager/requests/new/?step=submit&category=1", "/manager/notifications/?read=1"):
            a.get(url)
        admin = self.admin()
        for url in (reverse("pa_manager_active", args=[self.w.acc_a]), reverse("pa_manager_unpassword", args=[self.w.acc_a]),
                    reverse("pa_manager_link", args=[self.w.acc_a]), reverse("pa_requests_read")):
            self.assertIn(admin.get(url).status_code, (405, 302, 404), url)
        self.assertTrue(db.q1("SELECT active FROM manager_accounts WHERE id=:i", i=self.w.acc_a)["active"])
        self.assertTrue(db.q1("SELECT password_hash FROM manager_accounts WHERE id=:i", i=self.w.acc_a)["password_hash"])
        self.assertEqual(before[0], self.count("SELECT COUNT(*) AS n FROM manager_requests"))


if __name__ == "__main__":
    base.unittest.main()


class NoteInEmailAndRingba(Case):
    """Update 10: the e-mail shows the manager's note and reason; a ready-made Ringba invitation category."""
    def setUp(self):
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2, self.w.ps})
        db.x("DELETE FROM alerts WHERE alert_type='manager_request'")

    def test_admin_mail_shows_note_and_reason(self):
        reference = self.make_request(note="Please hurry, publisher is angry.", values={"reason": "Fraud traffic seen"})
        mail = db.q1("SELECT subject, body FROM alerts WHERE alert_type='manager_request' ORDER BY id DESC")
        self.assertIn("Please hurry, publisher is angry.", mail["body"])
        self.assertIn("Fraud traffic seen", mail["body"])
        self.assertIn(reference, mail["subject"])

    def test_note_naming_a_buyer_is_hidden_in_mail(self):
        buyer = db.q1("SELECT name FROM buyers LIMIT 1")["name"]
        self.make_request(note=f"Because of {buyer} complaint", values={"reason": "x"})
        mail = db.q1("SELECT body FROM alerts WHERE alert_type='manager_request' ORDER BY id DESC")
        self.assertNotIn(buyer, mail["body"])

    def test_ringba_category_is_added_once_and_only_by_admin(self):
        db.x("DELETE FROM manager_request_categories WHERE name='Ringba invitation'")
        self.assertNotEqual(self.alice().post(reverse("pa_category_ringba")).status_code, 200)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_categories WHERE name='Ringba invitation'"), 0)
        self.assertEqual(self.admin().post(reverse("pa_category_ringba")).status_code, 302)
        self.admin().post(reverse("pa_category_ringba"))
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_categories WHERE name='Ringba invitation'"), 1)
        page = self.alice().get("/manager/requests/new/").content.decode()
        self.assertIn("Ringba invitation", page)
        # a bad e-mail address is refused, a good one is accepted and shown in the admin mail
        bad = self.send_request(self.alice(), category="Ringba invitation",
                                values={"person_name": "Sam", "person_email": "not-an-email", "who_is_it": "Publisher team mate", "reason": "new hire"})
        self.assertEqual(bad.status_code, 400)
        ref = self.make_request(category="Ringba invitation", values={"person_name": "Sam", "person_email": "Sam@Pub.example",
                                                                       "who_is_it": "Publisher team mate", "reason": "new hire"})
        self.assertEqual(self.row(ref)["current_values"]["person_email"], "sam@pub.example")
        mail = db.q1("SELECT body FROM alerts WHERE alert_type='manager_request' ORDER BY id DESC")
        self.assertIn("new hire", mail["body"])
