"""database.py - all reading/writing of the local SQLite database.

Every method opens a short-lived connection. That keeps things simple and safe
because the dashboard and the runner are two separate programs sharing one file.
"""

import sqlite3                      # SQLite database that ships with Python
import time                         # for the heartbeat timestamp
from pathlib import Path

import config                       # DB_PATH setting
from database.models import (SCHEMA, PLACE_DATA_FIELDS, make_key, READY, FAILED,
                             PROCESSING, AWAITING_APPROVAL, APPROVED,
                             JOB_VERIFICATION_REQUIRED, JOB_API_PAUSED, JOB_BUDGET_PAUSED)


class Database:
    def __init__(self, path=None):
        self.path = str(path or config.DB_PATH)                  # where the .db file lives
        Path(self.path).parent.mkdir(parents=True, exist_ok=True) # make sure the database folder exists
        self.init_schema()                                       # create tables if missing

    # ---------- low level helpers ----------
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)   # wait up to 30s if another program is writing
        conn.row_factory = sqlite3.Row                  # rows behave like dictionaries
        conn.execute("PRAGMA journal_mode=WAL")         # lets readers and a writer work together
        return conn

    def execute(self, sql, params=()):
        """Run an INSERT/UPDATE/DELETE. Returns the new row id (for INSERT)."""
        conn = self._connect()
        try:
            cursor = conn.execute(sql, params)   # ? marks in sql are replaced by params (safe from injection)
            conn.commit()                        # save the change
            return cursor.lastrowid
        finally:
            conn.close()                         # always close, even after an error

    def query(self, sql, params=()):
        """Run a SELECT. Returns a list of dictionaries."""
        conn = self._connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def init_schema(self):
        conn = self._connect()
        try:
            conn.executescript(SCHEMA)           # run all CREATE TABLE statements
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
            for name, column_type in (("search_location_index", "INTEGER"),
                                      ("search_category_index", "INTEGER"),
                                      ("resume_at", "REAL")):
                if name not in columns:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {column_type} DEFAULT 0")
            conn.commit()
        finally:
            conn.close()

    # ---------- jobs ----------
    def create_job(self, locations, categories, max_results, radius_m, mode):
        latest = self.latest_job()
        if latest and latest["status"] in (
                JOB_VERIFICATION_REQUIRED, JOB_API_PAUSED, JOB_BUDGET_PAUSED):
            raise ValueError("Resolve the Google access restriction or paused request budget before starting another job.")
        return self.execute(
            "INSERT INTO jobs (locations, categories, max_results, radius_m, mode) VALUES (?,?,?,?,?)",
            ("\n".join(locations), "|".join(categories), int(max_results), int(radius_m), mode),
        )

    def get_job(self, job_id):
        rows = self.query("SELECT * FROM jobs WHERE id=?", (job_id,))
        return rows[0] if rows else None

    def latest_job(self):
        rows = self.query("SELECT * FROM jobs ORDER BY id DESC LIMIT 1")
        return rows[0] if rows else None

    def update_job(self, job_id, **fields):
        """update_job(3, status='running', phase='submission') changes those columns."""
        if not fields:
            return
        assignments = ", ".join(f"{name}=?" for name in fields)   # "status=?, phase=?"
        self.execute(f"UPDATE jobs SET {assignments} WHERE id=?", (*fields.values(), job_id))

    def bump(self, job_id, counter):
        """Add 1 to a counter column such as 'submitted'."""
        if counter not in ("discovered", "submitted", "duplicates", "failed", "rejected"):
            raise ValueError("unknown counter")              # protects the SQL text
        self.execute(f"UPDATE jobs SET {counter}={counter}+1 WHERE id=?", (job_id,))

    def heartbeat(self, job_id):
        self.execute("UPDATE jobs SET heartbeat=? WHERE id=?", (time.time(), job_id))

    def runner_is_alive(self, job):
        """True if the runner reported in during the last 20 seconds."""
        return bool(job) and (time.time() - (job.get("heartbeat") or 0)) < 20

    def reserve_google_api_request(self, job_id, kind, daily_limit, monthly_limit, now=None):
        """Record a request unless the scraper's rolling daily or monthly budget is exhausted.

        Returns None when reserved, or the earliest timestamp at which a request can be reserved.
        """
        now = time.time() if now is None else now
        daily_window = 24 * 60 * 60
        monthly_window = 31 * daily_window
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "DELETE FROM google_api_usage WHERE requested_at<=?",
                (now - monthly_window,),
            )
            retry_at = now
            for window_seconds, limit in (
                    (daily_window, daily_limit), (monthly_window, monthly_limit)):
                rows = conn.execute(
                    "SELECT requested_at FROM google_api_usage WHERE requested_at>? "
                    "ORDER BY requested_at",
                    (now - window_seconds,),
                ).fetchall()
                if len(rows) >= limit:
                    retry_at = max(retry_at, rows[0]["requested_at"] + window_seconds)
            if retry_at > now:
                conn.rollback()
                return retry_at
            conn.execute(
                "INSERT INTO google_api_usage (job_id, kind, requested_at) VALUES (?,?,?)",
                (job_id, kind, now),
            )
            conn.commit()
            return None
        finally:
            conn.close()

    def google_api_usage_summary(self, job_id, daily_limit, monthly_limit, now=None):
        """Return this job's request count and scraper-wide rolling window totals."""
        now = time.time() if now is None else now
        totals = self.query(
            "SELECT "
            "SUM(CASE WHEN requested_at>? THEN 1 ELSE 0 END) AS daily_count, "
            "SUM(CASE WHEN requested_at>? THEN 1 ELSE 0 END) AS monthly_count "
            "FROM google_api_usage",
            (now - 24 * 60 * 60, now - 31 * 24 * 60 * 60),
        )[0]
        by_kind = self.query(
            "SELECT kind, COUNT(*) AS count FROM google_api_usage "
            "WHERE job_id=? GROUP BY kind ORDER BY kind",
            (job_id,),
        )
        return {
            "job_count": sum(row["count"] for row in by_kind),
            "by_kind": {row["kind"]: row["count"] for row in by_kind},
            "daily_count": totals["daily_count"] or 0,
            "monthly_count": totals["monthly_count"] or 0,
            "daily_limit": daily_limit,
            "monthly_limit": monthly_limit,
        }

    def pause_budget_job(self, job_id, resume_at, message):
        self.update_job(job_id, status=JOB_BUDGET_PAUSED, resume_at=resume_at,
                        current_text="Google request budget reached — waiting to resume",
                        last_error=message)

    def claim_budget_resume(self, job_id):
        conn = self._connect()
        try:
            cursor = conn.execute(
                "UPDATE jobs SET status='created', command='run', resume_at=0 "
                "WHERE id=? AND status=? AND resume_at<=?",
                (job_id, JOB_BUDGET_PAUSED, time.time()),
            )
            conn.commit()
            return cursor.rowcount == 1
        finally:
            conn.close()

    # ---------- places ----------
    def find_duplicate(self, place):
        """Return a text reason if this place is already stored, otherwise None.

        Rule 1: same Google Place ID.
        Rule 2 (only when there is no Place ID): same name + address, or
                same name and nearly the same coordinates.
        """
        if place.get("place_id"):
            rows = self.query("SELECT id FROM places WHERE place_id=?", (place["place_id"],))
            return f"same Place ID ({place['place_id']})" if rows else None

        name_key = make_key(place.get("name"))
        address_key = make_key(place.get("address"))
        if name_key and address_key:
            rows = self.query("SELECT id FROM places WHERE name_key=? AND address_key=?",
                              (name_key, address_key))
            if rows:
                return "same name and address"
        if name_key and place.get("latitude") is not None and place.get("longitude") is not None:
            rows = self.query(    # 0.0003 degrees is roughly 30 metres
                "SELECT id FROM places WHERE name_key=? AND ABS(latitude-?)<0.0003 AND ABS(longitude-?)<0.0003",
                (name_key, place["latitude"], place["longitude"]))
            if rows:
                return "same name and coordinates"
        return None

    def insert_place(self, job_id, place, status=READY, error=""):
        columns = PLACE_DATA_FIELDS + ["job_id", "name_key", "address_key", "status", "error"]
        values = [place.get(field) for field in PLACE_DATA_FIELDS]
        values += [job_id, make_key(place.get("name")), make_key(place.get("address")), status, error]
        marks = ",".join("?" for _ in columns)                     # "?,?,?,..."
        return self.execute(f"INSERT INTO places ({','.join(columns)}) VALUES ({marks})", values)

    def update_place(self, row_id, **fields):
        fields["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")  # remember when it changed
        assignments = ", ".join(f"{name}=?" for name in fields)
        self.execute(f"UPDATE places SET {assignments} WHERE id=?", (*fields.values(), row_id))

    def get_place(self, row_id):
        rows = self.query("SELECT * FROM places WHERE id=?", (row_id,))
        return rows[0] if rows else None

    def places_for_job(self, job_id):
        return self.query("SELECT * FROM places WHERE job_id=? ORDER BY id", (job_id,))

    def reset_interrupted(self, job_id):
        """After a crash, records stuck 'processing'/'awaiting' go back to 'ready'."""
        self.execute("UPDATE places SET status=? WHERE job_id=? AND status IN (?,?,?)",
                     (READY, job_id, PROCESSING, AWAITING_APPROVAL, APPROVED))

    def pending_places(self, job_id):
        return self.query("SELECT * FROM places WHERE job_id=? AND status=? ORDER BY id", (job_id, READY))

    def retry_failed(self, job_id):
        """Put failed records (that have valid data) back in the queue."""
        self.execute("UPDATE places SET status=?, error='' WHERE job_id=? AND status=? "
                     "AND error NOT LIKE 'Invalid data:%'", (READY, job_id, FAILED))
        self.execute("UPDATE jobs SET failed=(SELECT COUNT(*) FROM places WHERE job_id=? AND status=?) WHERE id=?",
                     (job_id, FAILED, job_id))

    # ---------- activity log ----------
    def log(self, job_id, message, level="INFO"):
        self.execute("INSERT INTO events (job_id, level, message) VALUES (?,?,?)", (job_id, level, message))

    def recent_events(self, job_id, limit=60):
        return self.query("SELECT created_at, level, message FROM events WHERE job_id=? "
                          "ORDER BY id DESC LIMIT ?", (job_id, limit))
