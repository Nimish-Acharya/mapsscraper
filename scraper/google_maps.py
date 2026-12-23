"""google_maps.py - talks to the official Google Places API (New).

Only the official, permitted API is used. No scraping of the Google Maps web
page, no CAPTCHA tricks. Google's terms, rate limits and attribution rules apply.
"""

import json          # read the sample-data file
import math          # math.cos is needed to turn metres into degrees of longitude
import re
import time          # time.sleep slows us down between requests
from pathlib import Path

import requests      # the library that makes HTTP requests

import config
from database.database import Database
from logger import get_logger

log = get_logger()

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"   # Text Search (New)

# The "field mask" tells Google exactly which fields we want back.
# Asking for fewer fields keeps the request cheaper.
FIELD_MASK = ",".join([
    "places.id", "places.displayName", "places.formattedAddress",
    "places.editorialSummary", "places.types", "places.primaryType",
    "places.primaryTypeDisplayName", "places.nationalPhoneNumber",
    "places.internationalPhoneNumber", "places.websiteUri",
    "places.location", "places.photos", "nextPageToken",
])
MIN_REQUEST_INTERVAL_SECONDS = 1.0
_last_request_at = 0.0
_ACCESS_RESTRICTION = re.compile(
    r"captcha|not a robot|verify (?:that )?you are human|unusual traffic|automated queries|"
    r"access denied|temporarily blocked|blocked your request|verification required|security check",
    re.IGNORECASE,
)


class GoogleMapsError(Exception):
    """Raised when the API cannot give us data (bad key, quota, network...)."""


class GoogleAccessBlocked(GoogleMapsError):
    """Raised when Google reports an access restriction requiring human attention."""


class GoogleRateLimitExceeded(GoogleMapsError):
    """Raised when Google continues rate limiting after bounded backoff."""


class GoogleBudgetLimitReached(GoogleMapsError):
    """Raised before a Places request when the scraper's local request budget is exhausted."""

    def __init__(self, resume_at):
        self.resume_at = resume_at
        super().__init__(
            f"Scraper request safety limit reached; collection will resume after "
            f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(resume_at))}."
        )


def _wait_for_api_slot():
    global _last_request_at
    delay = MIN_REQUEST_INTERVAL_SECONDS - (time.monotonic() - _last_request_at)
    if delay > 0:
        time.sleep(delay)


def _record_api_request():
    global _last_request_at
    _last_request_at = time.monotonic()


def _raise_if_access_blocked(response):
    if response.status_code in (401, 403) or _ACCESS_RESTRICTION.search(response.text[:4000]):
        raise GoogleAccessBlocked(
            "Google Places API reported an access restriction or verification challenge. "
            "Collection stopped; resolve access manually before resuming."
        )


def _reserve_api_request(job_id, kind):
    resume_at = Database().reserve_google_api_request(
        job_id, kind, config.GOOGLE_DAILY_REQUEST_LIMIT, config.GOOGLE_MONTHLY_REQUEST_LIMIT
    )
    if resume_at is not None:
        raise GoogleBudgetLimitReached(resume_at)


def _post_with_retry(body, field_mask, job_id=None, usage_kind="place_search"):
    """POST to the API. Retries a few times when Google says 'slow down' or has a hiccup."""
    if not config.GOOGLE_API_KEY:
        raise GoogleMapsError("GOOGLE_MAPS_API_KEY is empty. Add it to your .env file.")
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": config.GOOGLE_API_KEY,     # our key
        "X-Goog-FieldMask": field_mask,              # which fields we want
    }
    last_problem = ""
    for attempt in range(1, 4):                      # try up to 3 times
        _wait_for_api_slot()
        _reserve_api_request(job_id, usage_kind)
        try:
            response = requests.post(SEARCH_URL, headers=headers, json=body, timeout=30)
            _record_api_request()
        except requests.RequestException as problem:     # network down, timeout, ...
            last_problem = f"network problem: {problem}"
        else:
            _raise_if_access_blocked(response)
            if response.status_code == 200:
                return response.json()                   # success
            last_problem = f"HTTP {response.status_code}: {response.text[:300]}"
            if response.status_code == 429 and attempt == 3:
                raise GoogleRateLimitExceeded(
                    "Google Places API continued rate limiting after bounded backoff. "
                    "Collection stopped; wait before resuming."
                )
            if response.status_code not in (429, 500, 502, 503, 504):
                break                                    # not worth retrying (e.g. 403 bad key)
        wait = 2 ** attempt                              # 2s, 4s, 8s
        log.warning("Google API problem (%s). Retrying in %ss", last_problem, wait)
        time.sleep(wait)
    raise GoogleMapsError(last_problem)


def find_area(location_text, radius_m, job_id=None):
    """Turn a place name like 'Patan, Lalitpur' into a search rectangle.

    Returns a dict with 'low' and 'high' corners (latitude/longitude), or None.
    """
    if config.USE_SAMPLE_DATA:
        return {"low": {"latitude": 27.0, "longitude": 85.0},
                "high": {"latitude": 28.0, "longitude": 86.0}}
    data = _post_with_retry({"textQuery": f"{location_text}, Nepal", "pageSize": 1},
                            "places.location,places.displayName", job_id, "location_lookup")
    places = data.get("places", [])
    if not places:
        return None                                      # Google did not recognise the location
    lat = places[0]["location"]["latitude"]
    lng = places[0]["location"]["longitude"]
    lat_delta = radius_m / 111_320                       # 1 degree of latitude ~ 111,320 m
    lng_delta = radius_m / (111_320 * math.cos(math.radians(lat)))   # degrees shrink toward the poles
    return {"low": {"latitude": lat - lat_delta, "longitude": lng - lng_delta},
            "high": {"latitude": lat + lat_delta, "longitude": lng + lng_delta}}


def search_places(term, location_text, area, max_results, job_id=None):
    """Yield raw place dictionaries from Google, one by one, up to max_results."""
    if config.USE_SAMPLE_DATA:                           # offline testing with fictional data
        sample = json.loads((Path(__file__).parent / "sample_data.json").read_text(encoding="utf-8"))
        for raw in sample["places"][:max_results]:
            yield raw
        return

    body = {"textQuery": f"{term} in {location_text}, Nepal",
            "pageSize": min(20, max_results),            # the API allows at most 20 per page
            "locationRestriction": {"rectangle": area}}  # stay inside our radius
    sent = 0
    for _page in range(3):                               # Google returns at most 3 pages (60 results)
        data = _post_with_retry(body, FIELD_MASK, job_id, "place_search")
        for raw in data.get("places", []):
            yield raw
            sent += 1
            if sent >= max_results:
                return
        token = data.get("nextPageToken")                # a ticket for the next page
        if not token:
            return                                       # no more pages
        body["pageToken"] = token
        time.sleep(0.5)                                  # polite pause between pages


def get_photo_url(photo_name, job_id=None):
    """Ask Google for a temporary image link for one photo. Returns '' on any problem."""
    if not photo_name or not config.GOOGLE_API_KEY:
        return ""
    url = f"https://places.googleapis.com/v1/{photo_name}/media"
    try:
        _wait_for_api_slot()
        _reserve_api_request(job_id, "photo")
        response = requests.get(url, params={"maxWidthPx": 800, "skipHttpRedirect": "true",
                                             "key": config.GOOGLE_API_KEY}, timeout=20)
        _record_api_request()
        _raise_if_access_blocked(response)
        if response.status_code == 429:
            raise GoogleRateLimitExceeded(
                "Google Places API rate limited a photo request. Collection stopped; wait before resuming."
            )
        if response.status_code == 200:
            return response.json().get("photoUri", "")   # the temporary image URL
    except requests.RequestException:
        pass
    return ""
