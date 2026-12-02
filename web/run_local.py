"""Start the web app on YOUR computer:   python web/run_local.py
Then open http://127.0.0.1:8000 in your browser. Press Ctrl+C to stop.
Check that your database matches the app (read only):   python web/run_local.py check_db
Check the affiliate manager portal (read only):         python web/run_local.py check_portal
It reads DATABASE_URL (and ADMIN_PIN) from the .env file in the main project folder."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["DJANGO_LOCAL"] = "true"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "p2cweb.settings")

if __name__ == "__main__":
    from django.core.management import execute_from_command_line
    if sys.argv[1:] in (["check_db"], ["check_portal"]):
        execute_from_command_line(["manage.py", sys.argv[1]])
    else:
        # --noreload: one process, so the automatic secret key stays the same while it runs
        execute_from_command_line(["manage.py", "runserver", "127.0.0.1:8000", "--noreload"])
