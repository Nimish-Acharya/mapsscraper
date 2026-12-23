"""form_filler.py - types a place into the destination form like a human would.

It only uses what a visitor can see: labels, placeholders, roles and buttons.
It never reads the website's source code and never calls its backend.
"""

import re
import time

import config
from automation.browser import WebsiteUnavailable


class FormError(Exception):
    """The form refused our data or something on the page was not as expected."""


class FormFiller:
    def __init__(self, page):
        self.page = page                                   # the Playwright browser tab

    # ---------- finding fields ----------
    def find_field(self, key, required=True):
        """Find the input for `key` (like 'name'). Tries label, then placeholder, then name/id."""
        for hint in config.FORM_FIELD_HINTS[key]:
            pattern = re.compile(hint, re.IGNORECASE)
            found = self.page.get_by_label(pattern)              # 1) the visible label text
            if found.count() >= 1:
                return found.first                               # .first = the first match
            found = self.page.get_by_placeholder(pattern)        # 2) the grey placeholder text
            if found.count() >= 1:
                return found.first
        for part in config.FORM_FIELD_ATTRIBUTES.get(key, []):   # 3) the name= / id= attribute
            found = self.page.locator(
                f"input[name*='{part}' i], textarea[name*='{part}' i], select[name*='{part}' i], "
                f"input[id*='{part}' i], textarea[id*='{part}' i], select[id*='{part}' i]")
            if found.count() >= 1:
                return found.first
        if required:
            raise FormError(f"Could not find the '{key}' field on the page. "
                            f"Add its label to FORM_FIELD_HINTS in config.py.")
        return None

    def _fill_text(self, key, value, required=False):
        """Type a text value into a field. Empty values are skipped (we never invent data)."""
        if value is None or str(value).strip() == "":
            return
        field = self.find_field(key, required=required)
        if field is None:
            return                                         # optional field not on this form
        field.fill(str(value))                             # clears the box and types the text
        field.press("Tab")                                 # leave the field so the page notices the change

    # ---------- establishment type ----------
    def _choose_type(self, type_name):
        field = self.find_field("type")
        tag = field.evaluate("element => element.tagName.toLowerCase()")   # 'select', 'input', 'button'...
        if tag == "select":                                # a normal HTML dropdown
            field.select_option(label=type_name)
            return
        field.click()                                      # custom dropdown: open it, click the option
        option = self.page.get_by_role("option", name=re.compile(rf"^\s*{re.escape(type_name)}\s*$", re.I))
        if option.count() == 0:                            # some libraries do not use role=option
            option = self.page.get_by_text(re.compile(rf"^\s*{re.escape(type_name)}\s*$", re.I))
        if option.count() == 0:
            raise FormError(f"Dropdown has no option called '{type_name}'.")
        option.first.click()

    # ---------- map marker ----------
    def _verify_location(self, latitude, longitude):
        """Check the coordinate boxes hold our numbers and the map shows a marker."""
        for key, expected in (("latitude", latitude), ("longitude", longitude)):
            shown = self.find_field(key).input_value().strip()
            try:
                matches = abs(float(shown) - float(expected)) < 0.0005   # ~50 m tolerance
            except ValueError:
                matches = False
            if not matches:
                raise FormError(f"{key} box shows '{shown}' but we entered {expected}.")
        if config.MARKER_CHECK:
            marker = self.page.locator(config.MARKER_SELECTOR)
            try:
                marker.first.wait_for(state="visible", timeout=6000)     # wait for the pin to appear
            except Exception:
                raise FormError("No map marker became visible. Check MARKER_SELECTOR in .env "
                                "(or set MARKER_CHECK=false).")

    # ---------- validation messages ----------
    def collect_errors(self):
        """Return visible validation messages from the page (empty list = none)."""
        messages = []
        invalid = self.page.evaluate(                       # browser-native HTML5 validation
            "() => Array.from(document.querySelectorAll(':invalid'))"
            ".map(e => (e.name || e.id || e.tagName) + ': ' + e.validationMessage)")
        messages += invalid
        for text in self.page.locator(".error, .error-message, .invalid-feedback, [data-error], "
                                      "[aria-invalid='true']").all_inner_texts():
            if text.strip():
                messages.append(text.strip())
        for text in self.page.locator("[role='alert']").all_inner_texts():   # alerts that sound like errors
            if re.search(r"error|invalid|required|failed|must", text, re.I):
                messages.append(text.strip())
        return messages

    # ---------- main steps ----------
    def open_form(self):
        """Steps 1-2: go to the page and wait until it is loaded."""
        try:
            self.page.goto(config.TARGET_URL, wait_until="domcontentloaded")
            self.page.wait_for_load_state("networkidle", timeout=config.PAGE_TIMEOUT_MS)
        except Exception as problem:
            text = str(problem)
            if "ERR_CONNECTION" in text or "ERR_NAME" in text or "net::" in text:
                raise WebsiteUnavailable(text.splitlines()[0])
            if "Timeout" in text:                           # networkidle timeouts are not fatal
                pass
            else:
                raise
        self.find_field("name")                             # the form must really be there

    def fill_place(self, place):
        """Steps 3-9: fill every available field, choose the type, check coordinates."""
        self._fill_text("name", place["name"], required=True)
        self._fill_text("address", place["address"], required=True)
        self._fill_text("description", place.get("description"))

        self._choose_type(place["establishment_type"])
        if place["establishment_type"] == "Other":          # an extra box appears after choosing Other
            extra = self.find_field("other_type", required=False)
            if extra is None:
                raise FormError("Selected 'Other' but the extra type box did not appear.")
            extra.wait_for(state="visible", timeout=5000)   # wait for it to show up
            extra.fill(place["other_type_description"])
            extra.press("Tab")

        self._fill_text("cuisines", place.get("cuisines"))
        self._fill_text("tags", place.get("tags"))
        self._fill_text("image_url", place.get("image_url"))
        self._fill_text("phone", place.get("phone"))
        self._fill_text("website", place.get("website"))
        self._fill_text("latitude", place["latitude"], required=True)
        self._fill_text("longitude", place["longitude"], required=True)
        time.sleep(0.5)                                     # give the map a moment to move the pin
        self._verify_location(place["latitude"], place["longitude"])

        errors = self.collect_errors()                      # Step 9: validate the populated form
        if errors:
            raise FormError("Form validation: " + "; ".join(errors[:4]))
