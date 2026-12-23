"""submission.py - presses Submit and waits for the website to confirm success."""

import re
import time

import config
from automation.form_filler import FormError


def click_submit(page):
    """Find the submit button by its visible text and click it."""
    for hint in config.SUBMIT_BUTTON_HINTS:
        button = page.get_by_role("button", name=re.compile(hint, re.IGNORECASE))
        if button.count() >= 1:
            button.first.click()
            return
    raise FormError("Could not find the submit button. Add its text to SUBMIT_BUTTON_HINTS in config.py.")


def wait_for_confirmation(page, filler, old_url):
    """Wait until a success message appears (or the page moves on). Raise FormError otherwise."""
    success = page.get_by_text(re.compile(config.SUCCESS_TEXT_HINTS, re.IGNORECASE))
    deadline = time.time() + config.SUBMIT_TIMEOUT_SECONDS          # stop waiting after this moment
    while time.time() < deadline:
        if success.count() >= 1 and success.first.is_visible():
            return                                                  # the website said it worked
        errors = filler.collect_errors()
        if errors:
            raise FormError("Website rejected the form: " + "; ".join(errors[:4]))
        if page.url.rstrip("/") != old_url.rstrip("/"):             # redirected away = success
            return
        time.sleep(0.4)
    raise FormError("No success confirmation appeared after submitting.")


def submit_form(page, filler):
    """Steps 10-11: submit using the website's own button and wait for confirmation."""
    old_url = page.url
    click_submit(page)
    wait_for_confirmation(page, filler, old_url)
