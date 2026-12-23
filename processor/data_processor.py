"""data_processor.py - cleans a place, adds cuisines/tags, adds the classification."""

import re

from processor.classifier import classify, GENERIC_TYPES

# Google type -> cuisine label.
CUISINE_BY_TYPE = {
    "indian_restaurant": "Indian", "chinese_restaurant": "Chinese", "italian_restaurant": "Italian",
    "japanese_restaurant": "Japanese", "thai_restaurant": "Thai", "korean_restaurant": "Korean",
    "pizza_restaurant": "Pizza", "fast_food_restaurant": "Fast food", "vegetarian_restaurant": "Vegetarian",
    "vegan_restaurant": "Vegan", "seafood_restaurant": "Seafood", "american_restaurant": "American",
    "mexican_restaurant": "Mexican", "middle_eastern_restaurant": "Middle Eastern",
    "mediterranean_restaurant": "Mediterranean", "barbecue_restaurant": "Barbecue",
    "hamburger_restaurant": "Burgers", "sushi_restaurant": "Sushi", "ramen_restaurant": "Ramen",
    "breakfast_restaurant": "Breakfast", "brunch_restaurant": "Brunch",
}
# Words in the name/description -> cuisine label.
CUISINE_KEYWORDS = {
    r"\bmomo": "Momo", r"newari|newa\b": "Newari", r"nepali|nepalese": "Nepali", r"thakali": "Thakali",
    r"tibetan": "Tibetan", r"thukpa": "Tibetan", r"\bindian\b": "Indian", r"\bchinese\b": "Chinese",
    r"\bkorean\b": "Korean", r"\bjapanese\b": "Japanese", r"\bitalian\b": "Italian", r"\bthai\b": "Thai",
    r"\bpizza": "Pizza", r"\bburger": "Burgers", r"sekuwa": "Sekuwa", r"\bbbq\b|barbecue": "Barbecue",
}
# Words in the name/description -> tag.
TAG_KEYWORDS = {
    r"rooftop": "Rooftop", r"\bvegan\b": "Vegan", r"vegetarian": "Vegetarian", r"organic": "Organic",
    r"live\s*music": "Live music", r"\bgarden\b": "Garden", r"heritage": "Heritage",
    r"family": "Family friendly", r"\bbuffet\b": "Buffet",
}


def _unique(items):
    """Remove repeats but keep the order."""
    seen, result = set(), []
    for item in items:
        if item and item.lower() not in seen:
            seen.add(item.lower())
            result.append(item)
    return result


def process_place(place):
    """Take the extractor's dict and return it with the final fields filled in."""
    text = f"{place.get('name', '')} {place.get('description', '')} {place.get('primary_type_label', '')}"
    types = [place.get("primary_type", "")] + list(place.get("types", []))

    cuisines = [CUISINE_BY_TYPE[t] for t in types if t in CUISINE_BY_TYPE]
    cuisines += [label for pattern, label in CUISINE_KEYWORDS.items() if re.search(pattern, text, re.I)]

    tags = [label for pattern, label in TAG_KEYWORDS.items() if re.search(pattern, text, re.I)]
    # Specific Google types (like "coffee_shop") also make readable tags.
    tags += [t.replace("_", " ").capitalize() for t in types
             if t and t not in GENERIC_TYPES and t not in CUISINE_BY_TYPE]

    establishment_type, other_description, reason = classify(place)
    place["cuisines"] = ", ".join(_unique(cuisines))
    place["tags"] = ", ".join(_unique(tags))
    place["establishment_type"] = establishment_type
    place["other_type_description"] = other_description
    place["classification_reason"] = reason
    place["google_types"] = ",".join(place.get("types", []))
    return place
