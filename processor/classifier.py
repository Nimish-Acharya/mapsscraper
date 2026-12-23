"""classifier.py - decides the establishment type using fixed rules (no AI/LLM).

The same input always gives the same answer. If we are unsure we choose "Other"
instead of guessing wrongly.
"""

import re   # regular expressions for whole-word keyword matching

# ---- Keyword lists (matched against the place name + description) ----
FOOD_TRUCK_WORDS = [r"food\s*truck"]
STREET_FOOD_WORDS = [r"street\s*food", r"chaat", r"pani\s*puri", r"panipuri", r"thela"]
LOCAL_EATERY_WORDS = [r"khaja", r"khajaghar", r"bhojanalaya", r"bhojanalay", r"dhaba", r"bhatti", r"local\s*eatery"]
CAFE_WORDS = [r"cafe", r"caf\u00e9", r"coffee", r"espresso", r"tea\s*house"]
BAKERY_WORDS = [r"bakery", r"bakers?", r"patisserie", r"pastry"]
BAR_WORDS = [r"\bbar\b", r"\bpub\b", r"brewery", r"tavern"]
HOTEL_WORDS = [r"\bhotel\b", r"\bresort\b", r"guest\s*house", r"\blodge\b", r"hostel"]
RESTAURANT_WORDS = [r"restaurant", r"kitchen", r"eatery", r"dining"]

# ---- Google "type" -> our category ----
TYPE_MAP = {
    "hotel": "Hotel", "lodging": "Hotel", "resort_hotel": "Hotel", "motel": "Hotel",
    "hostel": "Hotel", "guest_house": "Hotel", "bed_and_breakfast": "Hotel", "inn": "Hotel",
    "extended_stay_hotel": "Hotel", "farmstay": "Hotel",
    "cafe": "Cafe", "coffee_shop": "Cafe", "tea_house": "Cafe", "coffee_roastery": "Cafe",
    "bar": "Bar / pub", "pub": "Bar / pub", "wine_bar": "Bar / pub", "irish_pub": "Bar / pub",
    "bar_and_grill": "Bar / pub", "brewery": "Bar / pub",
    "bakery": "Bakery", "pastry_shop": "Bakery", "cake_shop": "Bakery",
    "restaurant": "Restaurant", "steak_house": "Restaurant", "fast_food_restaurant": "Restaurant",
    "meal_takeaway": "Restaurant",
}
# Types that tell us nothing useful about what the place is.
GENERIC_TYPES = {"food", "point_of_interest", "establishment", "store", "health", "service"}


def _matches(patterns, text):
    """True if any pattern is found in text (ignoring upper/lower case)."""
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def _humanise(google_type):
    """'dessert_shop' -> 'Dessert shop'."""
    return google_type.replace("_", " ").capitalize()


def _category_from_type(google_type):
    """Look up one Google type. Anything ending in _restaurant counts as Restaurant."""
    if google_type in TYPE_MAP:
        return TYPE_MAP[google_type]
    if google_type.endswith("_restaurant"):
        return "Restaurant"
    return None


def classify(place):
    """Return (establishment_type, other_description, reason)."""
    name = place.get("name", "")
    text = f"{name} {place.get('description', '')}"        # words we can search for keywords
    primary = place.get("primary_type", "")
    types = place.get("types", [])

    # 1. Very specific kinds first, because a food truck is also "a restaurant" to Google.
    if _matches(FOOD_TRUCK_WORDS, text) or primary == "food_truck" or "food_truck" in types:
        return "Other", "Food truck", "food truck keyword/type"
    if _matches(STREET_FOOD_WORDS, text):
        return "Street food", "", "street food keyword"
    if _matches(LOCAL_EATERY_WORDS, text):
        return "Local eatery", "", "local eatery keyword (khaja/bhojanalaya...)"

    # 2. Google's main type is the most trustworthy signal.
    category = _category_from_type(primary) if primary else None
    if category:
        return category, "", f"primary type '{primary}'"

    # 3. Otherwise walk through the other Google types in order.
    for google_type in types:
        category = _category_from_type(google_type)
        if category:
            return category, "", f"type '{google_type}'"

    # 4. Still unknown: try keywords in the name (order matters: more specific first).
    for patterns, label in ((BAKERY_WORDS, "Bakery"), (CAFE_WORDS, "Cafe"), (BAR_WORDS, "Bar / pub"),
                            (HOTEL_WORDS, "Hotel"), (RESTAURANT_WORDS, "Restaurant")):
        if _matches(patterns, name):
            return label, "", f"name keyword for {label}"

    # 5. Not sure -> "Other" with a short description taken from Google's own label.
    if place.get("primary_type_label"):
        return "Other", place["primary_type_label"], "Other: Google type label"
    specific = [t for t in ([primary] + types) if t and t not in GENERIC_TYPES]
    if specific:
        return "Other", _humanise(specific[0]), "Other: first specific Google type"
    return "Other", "Food and drink establishment", "Other: nothing specific known"
