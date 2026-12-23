"""search_manager.py - runs the searches for a job and stores what it finds."""

import config
from database import models
from processor.data_processor import process_place
from processor.validator import validate_place
from scraper import google_maps
from scraper.extractor import extract_place


class SearchManager:
    def __init__(self, db, job, control):
        self.db = db                  # the database helper
        self.job = job                # the job row (a dictionary)
        self.control = control        # lets us honour Pause / Stop

    def run(self):
        """Loop over every location and category until max_results is reached."""
        job_id = self.job["id"]
        locations = [x.strip() for x in self.job["locations"].split("\n") if x.strip()]
        categories = [x for x in self.job["categories"].split("|") if x]
        limit = int(self.job["max_results"])
        start_location = int(self.job.get("search_location_index") or 0)
        start_category = int(self.job.get("search_category_index") or 0)

        for location_index, location in enumerate(locations[start_location:], start_location):
            try:                                                  # find the search area once per location
                area = google_maps.find_area(location, int(self.job["radius_m"]), job_id)
            except (google_maps.GoogleAccessBlocked, google_maps.GoogleRateLimitExceeded,
                    google_maps.GoogleBudgetLimitReached):
                raise
            except google_maps.GoogleMapsError as problem:
                self.db.log(job_id, f"Could not look up '{location}': {problem}", "ERROR")
                self.db.update_job(job_id, search_location_index=location_index + 1,
                                   search_category_index=0)
                continue                                          # try the next location
            if area is None:
                self.db.log(job_id, f"Google did not recognise location '{location}'.", "WARNING")
                self.db.update_job(job_id, search_location_index=location_index + 1,
                                   search_category_index=0)
                continue

            category_start = start_category if location_index == start_location else 0
            for category_index, category in enumerate(categories[category_start:], category_start):
                if self._total_found() >= limit:
                    return                                        # we have enough
                term = config.CATEGORY_SEARCH_TERMS.get(category, category)
                self.db.update_job(job_id, current_location=location, current_category=category,
                                   current_text=f"Searching {category} in {location}")
                self.control.checkpoint()
                try:
                    for raw in google_maps.search_places(
                            term, location, area, limit - self._total_found(), job_id):
                        self.control.checkpoint()
                        self._handle_one(raw)
                        if self._total_found() >= limit:
                            return
                except (google_maps.GoogleAccessBlocked, google_maps.GoogleRateLimitExceeded,
                        google_maps.GoogleBudgetLimitReached):
                    raise
                except google_maps.GoogleMapsError as problem:    # an API failure must not stop the job
                    self.db.log(job_id, f"Google API failed for {category} in {location}: {problem}", "ERROR")
                if category_index + 1 == len(categories):
                    self.db.update_job(job_id, search_location_index=location_index + 1,
                                       search_category_index=0)
                else:
                    self.db.update_job(job_id, search_location_index=location_index,
                                       search_category_index=category_index + 1)

    def _total_found(self):
        return int(self.db.get_job(self.job["id"])["discovered"])

    def _handle_one(self, raw):
        job_id = self.job["id"]
        try:
            place = process_place(extract_place(raw, job_id))    # clean + classify
        except (google_maps.GoogleAccessBlocked, google_maps.GoogleRateLimitExceeded,
                google_maps.GoogleBudgetLimitReached):
            raise
        except Exception as problem:                              # one bad record must not stop the run
            self.db.log(job_id, f"Could not read a result: {problem}", "ERROR")
            return
        label = place.get("name") or "(no name)"

        reason = self.db.find_duplicate(place)                    # duplicate check
        if reason:
            self.db.bump(job_id, "duplicates")
            self.db.log(job_id, f"Skipped duplicate '{label}': {reason}", "INFO")
            return

        problems = validate_place(place)                          # data check
        if problems:
            self.db.insert_place(job_id, place, status=models.FAILED, error="Invalid data: " + "; ".join(problems))
            self.db.bump(job_id, "discovered")
            self.db.bump(job_id, "failed")
            self.db.log(job_id, f"'{label}' not usable: {'; '.join(problems)}", "WARNING")
            return

        self.db.insert_place(job_id, place, status=models.READY)
        self.db.bump(job_id, "discovered")
        self.db.log(job_id, f"Found '{label}' -> {place['establishment_type']}"
                            f"{' (' + place['other_type_description'] + ')' if place['establishment_type'] == 'Other' else ''}")
