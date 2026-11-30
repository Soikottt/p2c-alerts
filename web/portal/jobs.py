"""Long jobs (loading history, importing a file) run in the background, one at a time, while the page shows how far they are.

The job lives inside the running web app. If the web host restarts or goes to sleep, the job stops; nothing is damaged
(calls are updated, never doubled) and it can simply be started again. The 5-minute engine closes the half-done record.
It uses the same lock as the "Read from Ringba" buttons, so Ringba is never asked twice at the same moment.
"""
import logging
import threading

import audit  # main project
import db  # main project
import ringba_client as rc  # main project

from . import ringbajob
from .safe import scrub

log = logging.getLogger("portal")

_state = {}
_guard = threading.Lock()


def current():
    """The running job, or the last finished one ({} if there was none since the web app started)."""
    with _guard:
        return dict(_state)


def running():
    state = current()
    return bool(state) and not state["finished"]


def _set(**values):
    with _guard:
        _state.update(values)


def start(title, work, who):
    """work(say) -> (all good?, message). say(words, percent) reports progress.
    Returns False when another job (or a Ringba button) is busy."""
    if not ringbajob.busy.acquire(blocking=False):
        return False
    with _guard:
        _state.clear()
        _state.update(title=title, who=who, started=db.now_utc(), progress="Starting …", percent=0, finished=None,
                      good=None, message="")

    def say(words, percent=None):
        values = {"progress": str(words)[:200]}
        if percent is not None:
            values["percent"] = max(0, min(100, int(percent)))
        _set(**values)

    def run():
        good, message = False, "Stopped."
        try:
            good, message = work(say)
        except BaseException as e:                  # a job must always end, and always free the lock
            log.error("%s failed: %s", title, type(e).__name__)
            message = f"Stopped by a problem: {scrub(e) or type(e).__name__}"
        finally:
            rc.set_deadline(None)
            _set(finished=db.now_utc(), good=good, message=scrub(message, 1500), percent=100 if good else _state.get("percent", 0))
            ringbajob.busy.release()
            audit.log("web_job", "settings", title, detail=scrub(message, 500), who=who)

    try:
        threading.Thread(target=run, name="p2c-job", daemon=True).start()
    except RuntimeError:
        _set(finished=db.now_utc(), good=False, message="The job could not be started.")
        ringbajob.busy.release()
        return False
    audit.log("web_job_started", "settings", title, who=who)
    return True
