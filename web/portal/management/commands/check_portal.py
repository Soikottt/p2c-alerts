"""Is the affiliate manager portal set up? Read only:  python web/run_local.py check_portal"""
from django.core.management.base import BaseCommand

from portal.managerportal import prefs, schema, store


class Command(BaseCommand):
    help = "Check the affiliate manager portal (reads only)."

    def handle(self, *args, **options):
        if not schema.installed():
            self.stdout.write("The portal tables are NOT installed. See web/STAGE10_MIGRATION.md.")
            raise SystemExit(1)
        count = lambda sql: store.q1(sql)["n"]
        self.stdout.write("The portal tables are installed.")
        self.stdout.write(f"Manager logins: {count('SELECT COUNT(*) AS n FROM manager_accounts')} "
                          f"(switched on: {count('SELECT COUNT(*) AS n FROM manager_accounts WHERE active')})")
        self.stdout.write(f"Request categories switched on: "
                          f"{count('SELECT COUNT(*) AS n FROM manager_request_categories WHERE enabled')}")
        self.stdout.write(f"Requests: {count('SELECT COUNT(*) AS n FROM manager_requests')}")
        has_to = prefs.recipients_text() or prefs._setting("admin_emails")
        self.stdout.write("Request e-mail recipients: " + ("set" if has_to else "NOT SET (Portal settings or Emails page)"))
