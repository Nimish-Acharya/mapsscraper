"""models.py - the shape of the local database (tables) and the status words we use."""

import re   # re = regular expressions, used to clean text for comparing

# ---- Status words for a place record (stored in places.status) ----
READY = "ready"                        # collected + valid, waiting to be typed into the website
PROCESSING = "processing"              # the browser is working on it right now
AWAITING_APPROVAL = "awaiting_approval"  # Review mode: form filled, waiting for your decision
APPROVED = "approved"                  # you clicked Approve
REJECTED = "rejected"                  # you clicked Reject
SUBMITTED = "submitted"                # the website confirmed it saved the place
FAILED = "failed"                      # something went wrong (reason is in places.error)

# ---- Job state words (stored in jobs.status) ----
JOB_CREATED = "created"
JOB_RUNNING = "running"
JOB_PAUSED = "paused"
JOB_STOPPED = "stopped"
JOB_FINISHED = "finished"
JOB_WAITING_SITE = "waiting_for_website"   # website was down; records are kept for later
JOB_VERIFICATION_REQUIRED = "verification_required"
JOB_API_PAUSED = "api_paused"
JOB_BUDGET_PAUSED = "budget_paused"
JOB_FAILED = "failed"

# The columns of the `places` table that hold scraped information.
PLACE_DATA_FIELDS = [
    "place_id", "name", "address", "description", "establishment_type",
    "other_type_description", "cuisines", "tags", "image_url", "phone",
    "website", "latitude", "longitude", "google_types",
]

# SQL that creates the tables. "IF NOT EXISTS" makes it safe to run many times.
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,     -- unique job number
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'created',            -- what the runner is doing (runner writes this)
    command TEXT DEFAULT 'run',               -- what you asked for: run / pause / stop (dashboard writes this)
    mode TEXT DEFAULT 'review',               -- review or automatic
    locations TEXT,                           -- one location per line
    categories TEXT,                          -- categories separated by |
    max_results INTEGER DEFAULT 20,
    radius_m INTEGER DEFAULT 3000,
    phase TEXT DEFAULT 'discovery',           -- discovery or submission
    discovery_done INTEGER DEFAULT 0,         -- 1 once searching has finished
    discovered INTEGER DEFAULT 0,             -- new unique establishments found
    submitted INTEGER DEFAULT 0,
    duplicates INTEGER DEFAULT 0,
    failed INTEGER DEFAULT 0,
    rejected INTEGER DEFAULT 0,
    current_text TEXT DEFAULT '',             -- "what is happening now" sentence
    current_location TEXT DEFAULT '',
    current_category TEXT DEFAULT '',
    search_location_index INTEGER DEFAULT 0,
    search_category_index INTEGER DEFAULT 0,
    resume_at REAL DEFAULT 0,
    heartbeat REAL DEFAULT 0,                 -- time the runner last said "I'm alive"
    last_error TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS places (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER,
    place_id TEXT,                            -- Google's unique id
    name TEXT, address TEXT, description TEXT,
    establishment_type TEXT, other_type_description TEXT,
    cuisines TEXT, tags TEXT, image_url TEXT, phone TEXT, website TEXT,
    latitude REAL, longitude REAL, google_types TEXT,
    name_key TEXT, address_key TEXT,          -- cleaned name/address used to find duplicates
    status TEXT DEFAULT 'ready',
    error TEXT DEFAULT '',
    attempts INTEGER DEFAULT 0,
    screenshot TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_places_place_id ON places(place_id);
CREATE INDEX IF NOT EXISTS idx_places_status ON places(status);

CREATE TABLE IF NOT EXISTS events (          -- the activity log shown in the dashboard
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    level TEXT,
    message TEXT
);

CREATE TABLE IF NOT EXISTS google_api_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER,
    kind TEXT NOT NULL,
    requested_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_google_api_usage_requested_at ON google_api_usage(requested_at);
CREATE INDEX IF NOT EXISTS idx_google_api_usage_job_id ON google_api_usage(job_id);
"""


def make_key(text):
    """Turn 'Cafe  Mango, Patan!' into 'cafemangopatan' so two spellings compare equal."""
    if not text:                                   # None or empty -> empty key
        return ""
    return re.sub(r"[^a-z0-9]", "", text.lower())  # keep only letters and digits
