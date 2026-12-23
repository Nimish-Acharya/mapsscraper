"""Unit tests for the parts that need no browser: classifier, validator, extractor, duplicates."""
import time

import pytest
from database.database import Database
from processor.classifier import classify
from processor.data_processor import process_place
from processor.validator import validate_place
from scraper.extractor import extract_place
from scraper import google_maps


@pytest.mark.parametrize("place, expected_type, expected_other", [
    ({"name": "Blue Door", "primary_type": "restaurant", "types": ["restaurant"]}, "Restaurant", ""),
    ({"name": "Bean", "primary_type": "coffee_shop", "types": []}, "Cafe", ""),
    ({"name": "The Pub", "primary_type": "bar", "types": []}, "Bar / pub", ""),
    ({"name": "Daily Bread", "primary_type": "bakery", "types": []}, "Bakery", ""),
    ({"name": "Chaat Corner", "primary_type": "restaurant", "types": []}, "Street food", ""),
    ({"name": "Sherpa Hotel", "primary_type": "hotel", "types": ["lodging"]}, "Hotel", ""),
    ({"name": "Ram Khaja Ghar", "primary_type": "restaurant", "types": []}, "Local eatery", ""),
    ({"name": "Momo Food Truck", "primary_type": "restaurant", "types": []}, "Other", "Food truck"),
    ({"name": "Sweet", "primary_type": "dessert_shop", "primary_type_label": "Dessert shop", "types": []}, "Other", "Dessert shop"),
    ({"name": "Thing", "primary_type": "", "types": ["establishment"]}, "Other", "Food and drink establishment"),
    ({"name": "Sushi Zen", "primary_type": "sushi_restaurant", "types": []}, "Restaurant", ""),
])
def test_classifier(place, expected_type, expected_other):
    kind, other, _reason = classify(place)
    assert kind == expected_type and other == expected_other


def test_extractor_never_invents_data():
    place = extract_place({"id": "X1", "displayName": {"text": "Only Name"}})
    assert place["phone"] == "" and place["website"] == "" and place["description"] == ""
    assert place["latitude"] is None


def test_validator_flags_bad_records():
    base = {"name": "A", "address": "B", "latitude": 27.7, "longitude": 85.3,
            "establishment_type": "Cafe", "other_type_description": ""}
    assert validate_place(dict(base)) == []
    assert validate_place({**base, "latitude": 123}) != []                 # out of range
    assert validate_place({**base, "latitude": None}) != []                # missing
    assert validate_place({**base, "establishment_type": "Other"}) != []   # Other needs a description
    assert validate_place({**base, "website": "ftp://x"}) != []


def test_duplicate_detection(tmp_path):
    db = Database(tmp_path / "t.db")
    job = db.create_job(["x"], ["Cafes"], 5, 1000, "automatic")
    first = {"place_id": "P1", "name": "Cafe Mango", "address": "Patan", "latitude": 27.1, "longitude": 85.1}
    assert db.find_duplicate(first) is None
    db.insert_place(job, first)
    assert "Place ID" in db.find_duplicate({"place_id": "P1", "name": "Other name"})
    no_id = {"place_id": "", "name": "cafe  MANGO!", "address": "patan"}
    assert db.find_duplicate(no_id) == "same name and address"
    near = {"place_id": "", "name": "Cafe Mango", "address": "different", "latitude": 27.10005, "longitude": 85.10005}
    assert db.find_duplicate(near) == "same name and coordinates"
    assert db.find_duplicate({"place_id": "P2", "name": "Cafe Mango", "address": "Patan"}) is None


def test_reset_interrupted_records(tmp_path):
    db = Database(tmp_path / "nested" / "t.db")
    job = db.create_job(["x"], ["Cafes"], 5, 1000, "automatic")
    place = {"place_id": "", "name": "Cafe", "address": "Patan"}
    for status in ("processing", "awaiting_approval", "approved"):
        row_id = db.insert_place(job, place, status=status)
        assert db.get_place(row_id)["status"] == status
    db.reset_interrupted(job)
    assert all(row["status"] == "ready" for row in db.places_for_job(job))


def test_access_restriction_stops_without_retry(monkeypatch, tmp_path):
    class Response:
        status_code = 200
        text = "Unusual traffic detected. Verify that you are human."

    calls = []
    monkeypatch.setattr(google_maps.config, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(google_maps.config, "DB_PATH", tmp_path / "access.db")
    monkeypatch.setattr(google_maps, "_last_request_at", 0)
    monkeypatch.setattr(google_maps.time, "monotonic", lambda: 10)
    monkeypatch.setattr(google_maps.requests, "post", lambda *args, **kwargs: calls.append(1) or Response())

    with pytest.raises(google_maps.GoogleAccessBlocked):
        google_maps._post_with_retry({}, "places.id")
    assert len(calls) == 1


def test_rate_limit_uses_bounded_backoff_then_stops(monkeypatch, tmp_path):
    class Response:
        status_code = 429
        text = "Rate limit exceeded"

    calls, waits = [], []
    monkeypatch.setattr(google_maps.config, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(google_maps.config, "DB_PATH", tmp_path / "rate-limit.db")
    monkeypatch.setattr(google_maps, "_last_request_at", 0)
    monkeypatch.setattr(google_maps.time, "monotonic", lambda: 10)
    monkeypatch.setattr(google_maps.time, "sleep", waits.append)
    monkeypatch.setattr(google_maps.requests, "post", lambda *args, **kwargs: calls.append(1) or Response())

    with pytest.raises(google_maps.GoogleRateLimitExceeded):
        google_maps._post_with_retry({}, "places.id")
    assert len(calls) == 3
    assert 2 in waits and 4 in waits


def test_google_request_budget_enforces_rolling_windows(tmp_path):
    day_db = Database(tmp_path / "day.db")
    day_job = day_db.create_job(["Patan"], ["Cafes"], 5, 1000, "automatic")
    now = 1_700_000_000
    assert day_db.reserve_google_api_request(day_job, "place_search", 2, 10, now) is None
    assert day_db.reserve_google_api_request(day_job, "location_lookup", 2, 10, now + 1) is None
    assert day_db.reserve_google_api_request(
        day_job, "place_search", 2, 10, now + 2
    ) == now + 24 * 60 * 60
    usage = day_db.google_api_usage_summary(day_job, 2, 10, now + 2)
    assert (usage["job_count"], usage["daily_count"], usage["monthly_count"]) == (2, 2, 2)

    month_db = Database(tmp_path / "month.db")
    month_job = month_db.create_job(["Patan"], ["Cafes"], 5, 1000, "automatic")
    assert month_db.reserve_google_api_request(month_job, "place_search", 10, 2, now) is None
    assert month_db.reserve_google_api_request(month_job, "place_search", 10, 2, now + 1) is None
    assert month_db.reserve_google_api_request(
        month_job, "place_search", 10, 2, now + 2
    ) == now + 31 * 24 * 60 * 60


def test_google_budget_prevents_the_next_outbound_request(monkeypatch, tmp_path):
    db_path = tmp_path / "budget.db"
    db = Database(db_path)
    job = db.create_job(["Patan"], ["Cafes"], 5, 1000, "automatic")
    now = time.time()
    assert db.reserve_google_api_request(job, "place_search", 1, 10, now) is None

    calls = []
    monkeypatch.setattr(google_maps.config, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(google_maps.config, "DB_PATH", db_path)
    monkeypatch.setattr(google_maps.config, "GOOGLE_DAILY_REQUEST_LIMIT", 1)
    monkeypatch.setattr(google_maps.config, "GOOGLE_MONTHLY_REQUEST_LIMIT", 10)
    monkeypatch.setattr(google_maps.time, "monotonic", lambda: 10)
    monkeypatch.setattr(google_maps.requests, "post",
                        lambda *args, **kwargs: calls.append(1))

    with pytest.raises(google_maps.GoogleBudgetLimitReached):
        google_maps._post_with_retry({}, "places.id", job)
    assert calls == []


def test_database_adds_budget_schema_to_existing_database(tmp_path):
    import sqlite3

    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, status TEXT)")

    db = Database(path)
    columns = {row["name"] for row in db.query("PRAGMA table_info(jobs)")}
    assert {"search_location_index", "search_category_index", "resume_at"} <= columns
    assert db.query("SELECT name FROM sqlite_master WHERE type='table' AND name='google_api_usage'")


def test_budget_job_cannot_be_claimed_before_resume_time(tmp_path):
    db = Database(tmp_path / "resume.db")
    job = db.create_job(["Patan"], ["Cafes"], 5, 1000, "automatic")
    db.pause_budget_job(job, time.time() + 3600, "Waiting for budget.")

    assert db.claim_budget_resume(job) is False
    assert db.get_job(job)["status"] == "budget_paused"
    db.update_job(job, resume_at=time.time() - 1)
    assert db.claim_budget_resume(job) is True
    assert db.get_job(job)["status"] == "created"


def test_database_persists_search_cursor(tmp_path):
    path = tmp_path / "jobs.db"
    db = Database(path)
    job = db.create_job(["Patan"], ["Restaurants", "Cafes"], 5, 1000, "automatic")
    db.update_job(job, search_location_index=0, search_category_index=1)

    reopened = Database(path)
    row = reopened.get_job(job)
    assert (row["search_location_index"], row["search_category_index"]) == (0, 1)
