"""dashboard/app.py - the control panel (Streamlit).

The dashboard NEVER does the scraping itself. It only:
  * creates a job in the database,
  * starts the runner (a separate Python process),
  * writes Pause / Resume / Stop commands and Approve / Reject decisions to the database.
"""

import subprocess      # to start the runner as its own process
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # so "import config" works

import pandas as pd    # makes nice tables
import streamlit as st

import config
from database import models
from database.database import Database

ROOT = Path(__file__).resolve().parent.parent
db = Database()

st.set_page_config(page_title="Maps Scraper", page_icon="🗺️", layout="wide")
st.title("🗺️ Google Maps Scraper → Add-Place Automation")


def start_runner(job_id):
    """Launch `python main.py run --job N` in the background; its output goes to logs/runner.log."""
    config.LOG_DIR.mkdir(exist_ok=True)
    out = open(config.LOG_DIR / "runner.log", "a", encoding="utf-8")
    subprocess.Popen([sys.executable, str(ROOT / "main.py"), "run", "--job", str(job_id)],
                     cwd=str(ROOT), stdout=out, stderr=out)


def build_run_summary(job, usage):
    lines = [
        f"Job: #{job['id']}",
        f"Status: {job['status']}",
        f"Phase: {job['phase']}",
        f"Locations: {(job['locations'] or '').replace(chr(10), ', ')}",
        f"Categories: {(job['categories'] or '').replace('|', ', ')}",
        f"Discovered: {job['discovered']}",
        f"Submitted: {job['submitted']}",
        f"Duplicates skipped: {job['duplicates']}",
        f"Failed: {job['failed']}",
        f"Rejected: {job['rejected']}",
        f"Google API requests this job: {usage['job_count']}",
        f"Scraper requests, last 24 hours: {usage['daily_count']}/{usage['daily_limit']}",
        f"Scraper requests, last 31 days: {usage['monthly_count']}/{usage['monthly_limit']}",
    ]
    if usage["by_kind"]:
        lines.append("Request types: " + ", ".join(
            f"{kind}={count}" for kind, count in usage["by_kind"].items()
        ))
    if job["last_error"]:
        lines.append(f"Last issue: {job['last_error']}")
    if job.get("resume_at"):
        resume_time = datetime.fromtimestamp(job["resume_at"]).astimezone()
        lines.append(f"Automatic resume check: {resume_time:%Y-%m-%d %H:%M:%S %Z}")
    events = db.recent_events(job["id"], 20)
    if events:
        lines.append("Recent activity:")
        lines.extend(f"- {event['level']}: {event['message']}" for event in reversed(events))
    return "\n".join(lines)


# ------------------------------------------------------------------ sidebar: settings
with st.sidebar:
    st.header("Search settings")
    locations_text = st.text_area("Locations (one per line)", "Patan, Lalitpur")
    categories = st.multiselect("Categories", list(config.CATEGORY_SEARCH_TERMS),
                                default=["Restaurants", "Cafes", "Local eateries"])
    max_results = st.number_input("Maximum establishments", 1, 1000, 20)
    radius_km = st.slider("Search radius (km)", 0.5, 20.0, 3.0, 0.5)
    mode_label = st.radio("Mode", ["Review (ask me before each submit)", "Automatic"])
    mode = "review" if mode_label.startswith("Review") else "automatic"

    st.caption(f"Target form: {config.TARGET_URL}")
    if config.USE_SAMPLE_DATA:
        st.warning("USE_SAMPLE_DATA is on: fictional test places, not Google data.")
    elif not config.GOOGLE_API_KEY:
        st.error("GOOGLE_MAPS_API_KEY is missing in .env")

    latest_job = db.latest_job()
    collection_paused = latest_job and latest_job["status"] in (
        models.JOB_VERIFICATION_REQUIRED, models.JOB_API_PAUSED, models.JOB_BUDGET_PAUSED)
    if collection_paused:
        st.caption("Starting a new job is disabled until the saved job is explicitly resumed.")
    if st.button("▶ Start new job", type="primary", width="stretch", disabled=bool(collection_paused)):
        locations = [x.strip() for x in locations_text.splitlines() if x.strip()]
        if not locations or not categories:
            st.error("Enter at least one location and one category.")
        else:
            new_id = db.create_job(locations, categories, max_results, int(radius_km * 1000), mode)
            start_runner(new_id)
            st.rerun()

job = db.latest_job()
if job is None:
    st.info("No jobs yet. Set your search in the sidebar and press **Start new job**.")
    st.stop()


# ------------------------------------------------------------------ live panel (refreshes itself)
@st.fragment(run_every=2)          # re-runs this function every 2 seconds
def live_panel():
    job = db.latest_job()
    alive = db.runner_is_alive(job)
    if (job["status"] == models.JOB_BUDGET_PAUSED and not alive
            and db.claim_budget_resume(job["id"])):
        start_runner(job["id"])
        st.rerun()
    usage = db.google_api_usage_summary(
        job["id"], config.GOOGLE_DAILY_REQUEST_LIMIT, config.GOOGLE_MONTHLY_REQUEST_LIMIT
    )
    st.subheader(f"Job #{job['id']} — {job['status']}  {'🟢 runner active' if alive else '⚪ runner not running'}")
    st.write(f"**Now:** {job['current_text'] or '—'}")
    st.write(f"**Location / category:** {job['current_location'] or '—'} / {job['current_category'] or '—'}")

    # Progress = finished records / records discovered (or / max while still searching).
    done = job["submitted"] + job["failed"] + job["rejected"]
    total = max(job["discovered"], 1)
    st.progress(min(done / total, 1.0), text=f"{done} of {job['discovered']} processed "
                                            f"(limit {job['max_results']}) — phase: {job['phase']}")
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Discovered", job["discovered"])
    c2.metric("Submitted", job["submitted"])
    c3.metric("Duplicates skipped", job["duplicates"])
    c4.metric("Failed", job["failed"])
    c5.metric("Rejected", job["rejected"])
    c6.metric("Google API calls", usage["job_count"])
    st.caption(
        f"Safety budget: {usage['daily_count']}/{usage['daily_limit']} requests in the last 24 hours; "
        f"{usage['monthly_count']}/{usage['monthly_limit']} in the last 31 days. "
        "Counts include this scraper only, not other apps using your Google Cloud project."
    )
    if job["last_error"]:
        st.error(job["last_error"])
    summary = build_run_summary(job, usage)
    with st.expander("Run summary", expanded=job["status"] != models.JOB_RUNNING):
        st.text(summary)
        st.download_button(
            "Download run summary", summary, f"job_{job['id']}_summary.txt", "text/plain",
            key=f"summary-{job['id']}",
        )
    if job["status"] == models.JOB_VERIFICATION_REQUIRED:
        st.warning(
            "Google Places access is restricted or requires verification. Collection has stopped and "
            "saved records are preserved. Resolve the issue manually in an authorized browser or "
            "Google Cloud Console; this app will not solve or bypass challenges. Confirm only after "
            "access is restored."
        )
        if st.button("I confirmed access is restored — resume collection", disabled=alive):
            db.update_job(job["id"], command="confirmed_run")
            start_runner(job["id"])
            st.rerun()
    elif job["status"] == models.JOB_API_PAUSED:
        st.warning("Google Places continued rate limiting after backoff. Wait before resuming.")
        if st.button("Resume collection after waiting", disabled=alive):
            db.update_job(job["id"], command="confirmed_run")
            start_runner(job["id"])
            st.rerun()
    elif job["status"] == models.JOB_BUDGET_PAUSED:
        resume_time = datetime.fromtimestamp(job["resume_at"]).astimezone()
        st.warning(
            f"The scraper-only safety limit is reached. It will make no more Google requests until "
            f"at least {resume_time:%Y-%m-%d %H:%M:%S %Z}, then resume automatically. "
            "For a project-wide hard cap, configure Google Cloud API quotas."
        )

    # ---- Controls ----
    b1, b2, b3, b4, b5 = st.columns(5)
    if b1.button("⏸ Pause", disabled=not alive):
        db.update_job(job["id"], command="pause")
    if b2.button("⏯ Resume", disabled=not alive):
        db.update_job(job["id"], command="run")
    if b3.button("⏹ Stop", disabled=not alive):
        db.update_job(job["id"], command="stop")
    if b4.button("🔁 Restart / resume saved job",
                 disabled=alive or job["status"] in (
                     models.JOB_VERIFICATION_REQUIRED, models.JOB_API_PAUSED, models.JOB_BUDGET_PAUSED)):
        db.update_job(job["id"], command="run")
        start_runner(job["id"])
    if b5.button("↩ Retry failed",
                 disabled=alive or job["status"] in (
                     models.JOB_VERIFICATION_REQUIRED, models.JOB_API_PAUSED, models.JOB_BUDGET_PAUSED)):
        db.retry_failed(job["id"])
        db.update_job(job["id"], command="run")
        start_runner(job["id"])

    new_mode = st.radio("Mode for this job", ["review", "automatic"],
                        index=0 if job["mode"] == "review" else 1, horizontal=True, key="modeswitch")
    if new_mode != job["mode"]:
        db.update_job(job["id"], mode=new_mode)

    # ---- Review panel ----
    waiting = db.query("SELECT * FROM places WHERE job_id=? AND status=? LIMIT 1",
                       (job["id"], models.AWAITING_APPROVAL))
    if waiting:
        place = waiting[0]
        st.divider()
        st.subheader("👀 Review before submit")
        left, right = st.columns([1, 1])
        with left:
            for label, key in (("Name", "name"), ("Address", "address"), ("Type", "establishment_type"),
                               ("Other type", "other_type_description"), ("Cuisines", "cuisines"),
                               ("Tags", "tags"), ("Phone", "phone"), ("Website", "website"),
                               ("Latitude", "latitude"), ("Longitude", "longitude"),
                               ("Place ID", "place_id"), ("Description", "description")):
                st.write(f"**{label}:** {place[key] if place[key] not in (None, '') else '—'}")
            a, r = st.columns(2)
            if a.button("✅ Approve & submit", type="primary", key=f"a{place['id']}"):
                db.update_place(place["id"], status=models.APPROVED)
            if r.button("❌ Reject", key=f"r{place['id']}"):
                db.update_place(place["id"], status=models.REJECTED)
        with right:
            if place["screenshot"] and Path(place["screenshot"]).exists():
                st.image(place["screenshot"], caption="The filled form in the browser")

    # ---- Activity log ----
    with st.expander("Activity log", expanded=True):
        events = db.recent_events(job["id"], 40)
        if events:
            st.dataframe(pd.DataFrame(events), width="stretch", hide_index=True)


live_panel()

# ------------------------------------------------------------------ data table
st.subheader("Collected establishments")
rows = db.places_for_job(job["id"])
if rows:
    frame = pd.DataFrame(rows)[["name", "establishment_type", "other_type_description", "address",
                                "cuisines", "phone", "latitude", "longitude", "status", "error"]]
    st.dataframe(frame, width="stretch", hide_index=True)
    st.download_button("Download CSV", frame.to_csv(index=False), "places.csv", "text/csv")
