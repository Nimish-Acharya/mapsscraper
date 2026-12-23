"""extractor.py - turns one raw Google result into our own clean dictionary.

Rule: never invent data. If Google did not give a value, the field stays empty.
"""

import config
from scraper import google_maps


def extract_place(raw, job_id=None):
    """raw = one item from the Google response. Returns a clean dict."""
    # .get("displayName", {}) returns {} if missing, so .get("text") never crashes.
    name = (raw.get("displayName") or {}).get("text", "").strip()
    summary = (raw.get("editorialSummary") or {}).get("text", "").strip()
    location = raw.get("location") or {}
    phone = raw.get("nationalPhoneNumber") or raw.get("internationalPhoneNumber") or ""

    image_url = ""
    if config.FETCH_IMAGES and raw.get("photos"):          # only when you turned images on
        image_url = google_maps.get_photo_url(raw["photos"][0].get("name", ""), job_id)

    return {
        "place_id": raw.get("id", "") or "",
        "name": name,
        "address": (raw.get("formattedAddress") or "").strip(),
        "description": summary,
        "image_url": image_url,
        "phone": phone.strip(),
        "website": (raw.get("websiteUri") or "").strip(),
        "latitude": location.get("latitude"),              # stays None if missing
        "longitude": location.get("longitude"),
        # Extra raw hints used later by the classifier (not typed into the website):
        "primary_type": raw.get("primaryType") or "",
        "primary_type_label": (raw.get("primaryTypeDisplayName") or {}).get("text", ""),
        "types": raw.get("types") or [],
    }
