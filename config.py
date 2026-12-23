"""config.py - every setting of the scraper lives here.

Values come from environment variables (read from the ".env" file).
If a variable is missing, a safe default is used.
"""

import os                              # os lets us read environment variables
from pathlib import Path               # Path is a friendly way to handle file paths

from dotenv import load_dotenv         # load_dotenv reads the ".env" file for us

# BASE_DIR = the folder that contains this config.py file (the project root).
# __file__ is the path of this file; resolve() makes it absolute; parent is its folder.
BASE_DIR = Path(__file__).resolve().parent

# Read ".env" (if it exists) and put its lines into os.environ.
load_dotenv(BASE_DIR / ".env")


def _get_bool(name, default):
    """Read an environment variable and turn text like 'true' into True."""
    value = os.getenv(name)                       # None if the variable is not set
    if value is None:                             # not set -> use the default
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")   # these words mean True


def _get_float(name, default):
    """Read an environment variable as a decimal number."""
    try:
        return float(os.getenv(name, default))    # try converting text to float
    except ValueError:                            # the text was not a number
        return float(default)                     # fall back to the default


# ---------------- Google ----------------
GOOGLE_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
FETCH_IMAGES = _get_bool("FETCH_IMAGES", False)
USE_SAMPLE_DATA = _get_bool("USE_SAMPLE_DATA", False)
GOOGLE_MONTHLY_REQUEST_LIMIT = max(1, int(_get_float("GOOGLE_MONTHLY_REQUEST_LIMIT", 1000)))
_daily_request_ceiling = max(1, GOOGLE_MONTHLY_REQUEST_LIMIT // 31)
GOOGLE_DAILY_REQUEST_LIMIT = max(1, min(
    int(_get_float("GOOGLE_DAILY_REQUEST_LIMIT", _daily_request_ceiling)),
    _daily_request_ceiling,
))

# ---------------- Destination website ----------------
TARGET_URL = os.getenv("TARGET_URL", "http://localhost:5173/add-place").strip()

# ---------------- Browser ----------------
HEADLESS = _get_bool("HEADLESS", False)
SLOW_MO_MS = int(_get_float("SLOW_MO_MS", 150))
SUBMIT_DELAY_SECONDS = _get_float("SUBMIT_DELAY_SECONDS", 1.0)
PAGE_TIMEOUT_MS = 20000            # how long to wait for the page/form before giving up
SUBMIT_TIMEOUT_SECONDS = 15        # how long to wait for the "success" confirmation

# ---------------- Marker check ----------------
MARKER_CHECK = _get_bool("MARKER_CHECK", True)
MARKER_SELECTOR = os.getenv(
    "MARKER_SELECTOR",
    ".leaflet-marker-icon, .mapboxgl-marker, [data-testid='map-marker']",
)

# ---------------- Storage ----------------
# If DB_PATH is relative (like data/scraper.db) it is placed inside the project folder.
_db_path = Path(os.getenv("DB_PATH", "data/scraper.db"))
DB_PATH = _db_path if _db_path.is_absolute() else BASE_DIR / _db_path
LOG_DIR = BASE_DIR / "logs"
SCREENSHOT_DIR = BASE_DIR / "data" / "screenshots"

# ---------------- Destination website options ----------------
# The destination dropdown offers exactly these eight establishment types.
ESTABLISHMENT_TYPES = [
    "Restaurant", "Cafe", "Bar / pub", "Bakery",
    "Street food", "Hotel", "Local eatery", "Other",
]

# Dashboard category name -> the words we send to Google Maps.
CATEGORY_SEARCH_TERMS = {
    "Restaurants": "restaurants",
    "Cafes": "cafes",
    "Bars / pubs": "bars and pubs",
    "Hotels": "hotels",
    "Bakeries": "bakeries",
    "Street food": "street food",
    "Local eateries": "khaja ghar local eatery",
    "Other food places": "dessert shop food court",
}

# How the scraper finds each form field on the destination page.
# Each list holds regular-expression "hints". They are tried against the field's
# label, then its placeholder, then its name/id attribute. If your website uses
# different wording, just add your wording to the right list - no code change needed.
FORM_FIELD_HINTS = {
    "name":        [r"^\s*(place|restaurant|business)?\s*name\s*\*?\s*$", r"name"],
    "address":     [r"^\s*(full\s+)?address\s*\*?\s*$", r"address", r"location"],
    "description": [r"description", r"about", r"details"],
    "type":        [r"^\s*(establishment\s+)?type\s*\*?\s*$", r"establishment\s*type", r"place\s*type", r"category"],
    "other_type":  [r"other.*type", r"specify", r"describe.*(type|establishment)", r"custom.*type"],
    "cuisines":    [r"cuisine", r"food\s*categor"],
    "tags":        [r"tags?"],
    "image_url":   [r"image", r"photo", r"picture"],
    "phone":       [r"phone", r"contact", r"mobile", r"tel"],
    "website":     [r"website", r"web\s*site", r"url"],
    "latitude":    [r"^\s*lat(itude)?\s*\*?\s*$", r"lat"],
    "longitude":   [r"^\s*(lng|lon|long)(itude)?\s*\*?\s*$", r"lng|lon"],
}
# Fallback: pieces of the HTML name="..." or id="..." attribute for each field.
FORM_FIELD_ATTRIBUTES = {
    "name": ["name"], "address": ["address"], "description": ["description", "about"],
    "type": ["type", "category"], "other_type": ["other", "custom"],
    "cuisines": ["cuisine"], "tags": ["tag"], "image_url": ["image", "photo"],
    "phone": ["phone", "contact"], "website": ["website", "url"],
    "latitude": ["lat"], "longitude": ["lng", "lon"],
}
SUBMIT_BUTTON_HINTS = [r"submit", r"add\s*place", r"save", r"create"]
SUCCESS_TEXT_HINTS = r"success|added|created|submitted|thank"
