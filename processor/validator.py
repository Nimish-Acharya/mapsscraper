"""validator.py - checks a processed place BEFORE we try to enter it into the website."""

import re

import config


def validate_place(place):
    """Return a list of problems. An empty list means the record is good."""
    problems = []

    if not place.get("name"):
        problems.append("name is missing")
    if not place.get("address"):
        problems.append("address is missing")

    lat, lng = place.get("latitude"), place.get("longitude")
    if lat is None or lng is None:
        problems.append("coordinates are missing")
    else:
        try:
            if not (-90 <= float(lat) <= 90):       # latitude must be within -90..90
                problems.append(f"latitude {lat} is out of range")
            if not (-180 <= float(lng) <= 180):     # longitude must be within -180..180
                problems.append(f"longitude {lng} is out of range")
        except (TypeError, ValueError):
            problems.append("coordinates are not numbers")

    if place.get("establishment_type") not in config.ESTABLISHMENT_TYPES:
        problems.append(f"unknown establishment type {place.get('establishment_type')!r}")
    if place.get("establishment_type") == "Other" and not place.get("other_type_description"):
        problems.append("type is Other but has no description")

    website = place.get("website")
    if website and not re.match(r"^https?://", website):
        problems.append("website is not a valid http(s) link")
    image = place.get("image_url")
    if image and not re.match(r"^https?://", image):
        problems.append("image URL is not a valid http(s) link")
    phone = place.get("phone")
    if phone and not re.match(r"^[0-9+\-()\s]{5,25}$", phone):
        problems.append("phone number has unusual characters")

    return problems
