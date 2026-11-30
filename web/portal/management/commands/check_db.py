from django.core.management.base import BaseCommand

from portal import dbcheck


class Command(BaseCommand):
    help = "Checks (read-only) that the database tables match what the web app expects."

    def handle(self, *args, **options):
        results, unknown = dbcheck.check()
        for r in results:
            if r["state"] == "ok":
                mark = "OK     "
            elif r["state"] == "missing":
                mark = "MISSING" + (" (optional)" if r["optional"] else "")
            else:
                mark = "PROBLEM"
            self.stdout.write(f"{mark}  {r['table']}")
            for p in r["problems"]:
                self.stdout.write(f"           - {p}")
            if r["extra"]:
                self.stdout.write(f"           not used yet: {', '.join(r['extra'])}")
        if unknown:
            self.stdout.write(f"Other tables not used yet: {', '.join(unknown)}")
        if dbcheck.is_healthy(results):
            self.stdout.write(self.style.SUCCESS("Database check passed."))
        else:
            self.stderr.write(self.style.ERROR("Database check found problems (see above)."))
            raise SystemExit(1)
