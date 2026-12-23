"""pipeline.py - the conductor: runs a whole job (search, then enter into the website)."""

import time
import traceback

import config
from automation.browser import BrowserSession, WebsiteUnavailable, website_is_reachable
from automation.form_filler import FormFiller, FormError
from automation.submission import submit_form
from database import models
from database.database import Database
from logger import get_logger
from scraper.google_maps import (
    GoogleAccessBlocked, GoogleBudgetLimitReached, GoogleRateLimitExceeded,
)
from scraper.search_manager import SearchManager

log = get_logger()


class StopRequested(Exception):
    """Raised inside the job when you press Stop."""


class JobControl:
    """Reads the Pause/Stop buttons from the database and reports 'I am alive'."""

    def __init__(self, db, job_id):
        self.db, self.job_id = db, job_id

    def checkpoint(self):
        """Call often. Blocks while paused, raises StopRequested when stopped."""
        self.db.heartbeat(self.job_id)
        job = self.db.get_job(self.job_id)
        if job["command"] == "stop":
            raise StopRequested()
        if job["command"] == "pause":
            self.db.update_job(self.job_id, status=models.JOB_PAUSED, current_text="Paused")
            while True:                                   # wait here until Resume or Stop
                time.sleep(1)
                self.db.heartbeat(self.job_id)
                command = self.db.get_job(self.job_id)["command"]
                if command == "stop":
                    raise StopRequested()
                if command == "run":
                    break
            self.db.update_job(self.job_id, status=models.JOB_RUNNING)


def _submit_all(db, job_id, control):
    """Phase 2: type each ready record into the website."""
    db.reset_interrupted(job_id)                          # recover records left half-done
    pending = db.pending_places(job_id)
    if not pending:
        return True
    if not website_is_reachable():
        db.log(job_id, f"Website {config.TARGET_URL} is not reachable. Records are kept; press Resume later.", "ERROR")
        return False
    config.SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    with BrowserSession() as page:
        filler = FormFiller(page)
        for record in pending:
            control.checkpoint()
            row_id, label = record["id"], record["name"]
            db.update_job(job_id, current_text=f"Entering '{label}' into the website")
            db.update_place(row_id, status=models.PROCESSING, attempts=record["attempts"] + 1)
            try:
                filler.open_form()                         # steps 1-2
                filler.fill_place(record)                  # steps 3-9

                if db.get_job(job_id)["mode"] == "review":   # Review mode: wait for your decision
                    shot = str(config.SCREENSHOT_DIR / f"place_{row_id}.png")
                    page.screenshot(path=shot, full_page=True)
                    db.update_place(row_id, status=models.AWAITING_APPROVAL, screenshot=shot)
                    db.update_job(job_id, current_text=f"Waiting for your approval: '{label}'")
                    while True:
                        control.checkpoint()
                        status = db.get_place(row_id)["status"]
                        if status in (models.APPROVED, models.REJECTED):
                            break
                        if db.get_job(job_id)["mode"] == "automatic":   # you switched mode: auto-approve
                            break
                        time.sleep(1)
                    if db.get_place(row_id)["status"] == models.REJECTED:
                        db.bump(job_id, "rejected")
                        db.log(job_id, f"Rejected by you: '{label}'")
                        continue                           # on to the next record

                submit_form(page, filler)                  # steps 10-11
                db.update_place(row_id, status=models.SUBMITTED, error="")   # step 12
                db.bump(job_id, "submitted")
                db.log(job_id, f"Submitted '{label}'")
            except StopRequested:
                db.update_place(row_id, status=models.READY)   # leave it for later
                raise
            except WebsiteUnavailable as problem:
                db.update_place(row_id, status=models.READY)
                db.log(job_id, f"Website became unavailable: {problem}. Progress saved.", "ERROR")
                return False
            except Exception as problem:                   # one failure must not stop everything
                short = str(problem).splitlines()[0][:300] if str(problem) else type(problem).__name__
                db.update_place(row_id, status=models.FAILED, error=short)
                db.bump(job_id, "failed")
                db.log(job_id, f"FAILED '{label}': {short}", "ERROR")
                log.error(traceback.format_exc())
            time.sleep(config.SUBMIT_DELAY_SECONDS)        # gentle pause
    return True


def _run_discovery_with_budget_wait(db, job_id, control):
    while True:
        control.checkpoint()
        try:
            SearchManager(db, db.get_job(job_id), control).run()
            return
        except GoogleBudgetLimitReached as problem:
            db.pause_budget_job(job_id, problem.resume_at, str(problem))
            db.log(job_id, str(problem), "WARNING")
            while time.time() < problem.resume_at:
                control.checkpoint()
                time.sleep(min(10, problem.resume_at - time.time()))
            db.update_job(job_id, status=models.JOB_RUNNING, resume_at=0,
                          last_error="", current_text="Request budget available — resuming collection")
            db.log(job_id, "Request budget available; collection resumed.")


def run_job(job_id):
    """Run (or resume) a job from start to finish."""
    db = Database()
    control = JobControl(db, job_id)
    job = db.get_job(job_id)
    if job is None:
        raise SystemExit(f"Job {job_id} does not exist.")
    if job["status"] in (models.JOB_VERIFICATION_REQUIRED, models.JOB_API_PAUSED) \
            and job["command"] != "confirmed_run":
        raise SystemExit("This job is paused. Confirm access restoration in the dashboard before resuming.")
    db.update_job(job_id, status=models.JOB_RUNNING, command="run", last_error="")
    db.log(job_id, "Job started" if not job["discovery_done"] else "Job resumed")
    try:
        if not job["discovery_done"]:                      # Phase 1: collect
            db.update_job(job_id, phase="discovery")
            _run_discovery_with_budget_wait(db, job_id, control)
            db.update_job(job_id, discovery_done=1)
        db.update_job(job_id, phase="submission")          # Phase 2: enter
        completed = _submit_all(db, job_id, control)
        db.update_job(job_id, status=models.JOB_FINISHED if completed else models.JOB_WAITING_SITE,
                      current_text="Finished" if completed else "Website unavailable - saved for later")
    except StopRequested:
        db.update_job(job_id, status=models.JOB_STOPPED, current_text="Stopped (progress saved)")
        db.log(job_id, "Stopped by you. Progress saved.")
    except GoogleAccessBlocked as problem:
        message = str(problem)
        db.update_job(job_id, status=models.JOB_VERIFICATION_REQUIRED,
                      command="access_blocked", last_error=message,
                      current_text="Google access restricted — human action required")
        db.log(job_id, message, "ERROR")
    except GoogleRateLimitExceeded as problem:
        message = str(problem)
        db.update_job(job_id, status=models.JOB_API_PAUSED,
                      command="api_paused", last_error=message,
                      current_text="Google API rate limit reached — collection paused")
        db.log(job_id, message, "WARNING")
    except Exception as problem:
        db.update_job(job_id, status=models.JOB_FAILED, last_error=str(problem)[:500], current_text="Crashed")
        db.log(job_id, f"Job crashed: {problem}", "ERROR")
        log.error(traceback.format_exc())
