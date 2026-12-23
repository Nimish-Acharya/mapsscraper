"""End-to-end tests: real Chromium + a local mock of the add-place page + sample data."""
import functools, http.server, threading, time
from pathlib import Path

import pytest
import config
from database import models
from database.database import Database
import pipeline
from scraper.google_maps import GoogleAccessBlocked, GoogleBudgetLimitReached

MOCK_DIR = Path(__file__).parent / "mock_site"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(MOCK_DIR)))   # port 0 = any free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "TARGET_URL", f"http://127.0.0.1:{server.server_address[1]}/add-place/")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "SCREENSHOT_DIR", tmp_path / "shots")
    monkeypatch.setattr(config, "USE_SAMPLE_DATA", True)
    monkeypatch.setattr(config, "HEADLESS", True)
    monkeypatch.setattr(config, "SLOW_MO_MS", 0)
    monkeypatch.setattr(config, "SUBMIT_DELAY_SECONDS", 0)
    yield Database()
    server.shutdown()


def test_automatic_mode_with_duplicates(env):
    job = env.create_job(["Patan"], ["Restaurants"], 6, 1000, "automatic")
    pipeline.run_job(job)
    row = env.get_job(job)
    assert (row["status"], row["discovered"], row["submitted"], row["duplicates"]) == ("finished", 5, 5, 1)


def test_one_failed_record_does_not_stop_the_rest(env):
    job = env.create_job(["Patan"], ["Cafes"], 5, 1000, "automatic")
    env.update_job(job, discovery_done=1)                          # skip searching; we insert by hand
    bad = {"name": "Bad", "address": "", "latitude": 27.7, "longitude": 85.3,   # empty address: site rejects it
           "establishment_type": "Cafe", "other_type_description": ""}
    good = {**bad, "name": "Good", "address": "Somewhere"}
    env.insert_place(job, bad); env.insert_place(job, good)
    pipeline.run_job(job)
    statuses = {p["name"]: p["status"] for p in env.places_for_job(job)}
    assert statuses == {"Bad": "failed", "Good": "submitted"}


def test_review_mode_approve_and_reject(env):
    job = env.create_job(["Patan"], ["Restaurants"], 2, 1000, "review")
    stop = threading.Event()

    def reviewer():                                                # plays the part of you in the dashboard
        decisions = ["approved", "rejected"]
        while not stop.is_set():
            waiting = env.query("SELECT id FROM places WHERE status='awaiting_approval'")
            if waiting and decisions:
                env.update_place(waiting[0]["id"], status=decisions.pop(0))
            time.sleep(0.3)
    threading.Thread(target=reviewer, daemon=True).start()
    pipeline.run_job(job)
    stop.set()
    row = env.get_job(job)
    assert (row["submitted"], row["rejected"], row["status"]) == (1, 1, "finished")


def test_website_down_keeps_records(env, monkeypatch):
    monkeypatch.setattr(config, "TARGET_URL", "http://127.0.0.1:9/add-place/")   # nothing listens on port 9
    job = env.create_job(["Patan"], ["Cafes"], 3, 1000, "automatic")
    pipeline.run_job(job)
    assert env.get_job(job)["status"] == "waiting_for_website"
    assert len(env.pending_places(job)) == 3


def test_google_access_block_pauses_and_preserves_saved_records(env, monkeypatch):
    job = env.create_job(["Patan"], ["Restaurants"], 5, 1000, "automatic")
    saved = {"name": "Saved cafe", "address": "Patan", "latitude": 27.7, "longitude": 85.3,
             "establishment_type": "Cafe", "other_type_description": ""}
    env.insert_place(job, saved)
    env.update_job(job, discovered=1, search_location_index=0, search_category_index=0)

    def blocked(*_args):
        raise GoogleAccessBlocked("Google Places API reported an access restriction.")

    monkeypatch.setattr(pipeline.SearchManager, "run", blocked)
    pipeline.run_job(job)

    row = env.get_job(job)
    assert row["status"] == models.JOB_VERIFICATION_REQUIRED
    assert row["discovered"] == 1
    assert len(env.places_for_job(job)) == 1
    with pytest.raises(SystemExit, match="Confirm access restoration"):
        pipeline.run_job(job)
    with pytest.raises(ValueError, match="Resolve the Google access restriction"):
        env.create_job(["Patan"], ["Cafes"], 5, 1000, "automatic")


def test_google_request_budget_waits_then_resumes(env, monkeypatch):
    job = env.create_job(["Patan"], ["Restaurants"], 5, 1000, "automatic")
    calls = []

    def pause_once(*_args):
        calls.append(True)
        if len(calls) == 1:
            raise GoogleBudgetLimitReached(time.time() - 1)

    monkeypatch.setattr(pipeline.SearchManager, "run", pause_once)
    pipeline.run_job(job)

    assert len(calls) == 2
    assert env.get_job(job)["status"] == models.JOB_FINISHED
