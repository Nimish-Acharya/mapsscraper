# Standalone Google Maps Scraper → Add-Place Automation

A completely independent application. It finds food and stay establishments with the
**official Google Places API (New)**, classifies them with fixed rules (no AI), stores them in its
own SQLite database, and types them into `http://localhost:5173/add-place` **through the browser
(Playwright), exactly like a person would**.

It never imports, reads or modifies the website's code, never calls its backend, never writes to
its database, and does not need to live in its project folder.

## 1. Setup (once)

Requires Python 3.9+.

```bash
cd google-maps-scraper
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env                # Windows: copy .env.example .env
```

In VS Code, choose **Run scraper dashboard (.venv)** from the Run and Debug menu. This launches
the app with the project environment instead of the system Python.

Open `.env` and set `GOOGLE_MAPS_API_KEY`. In Google Cloud Console enable **Places API (New)**
and billing for your project. Restrict the key to that API.

```bash
python main.py init-db              # optional: the database is also created automatically
```

## 2. Run

```bash
python main.py
```

This opens the dashboard in your browser. Make sure the destination website is running at
`TARGET_URL` when the automatic data entry starts (the scraper itself does not need its code).

1. Choose locations (one per line), categories, maximum establishments, radius, and the mode.
2. Press **Start new job**.
3. Use **Pause / Resume / Stop**. In **Review mode** the form is filled in the visible browser,
   a screenshot appears in the dashboard, and the scraper waits for **Approve** or **Reject**.
   You can switch to **Automatic** at any time.

Command-line alternative (no dashboard):

```bash
python main.py quick --location "Patan, Lalitpur" --categories Restaurants Cafes --max 20 --mode automatic
```

## 3. What it does, step by step

1. **Search** (`scraper/`): Text Search (New) per location × category, restricted to your radius.
2. **Extract** (`extractor.py`): name, address, description, phone, website, latitude, longitude, Place ID,
   optional image URL. Missing values stay **empty**; nothing is invented.
3. **Process** (`processor/`): cuisines and tags from Google types plus keyword rules; establishment type
   from `classifier.py`; validation in `validator.py`.
4. **De-duplicate** (`database/`): Place ID first; without one, name + address, or name + coordinates (~30 m).
5. **Enter** (`automation/`): open the form, fill by label/placeholder, pick the type, handle **Other**
   (waits for the extra box), check the coordinate boxes and map marker, honour the site's validation,
   press the site's submit button, wait for the success message, record the result.

A failed record is stored with its reason and the job continues. Everything is saved after each step,
so a stopped/crashed job resumes with **Restart / resume saved job**. If the website is down, collected records
stay in the database and the job ends as `waiting_for_website`.

If the Places API reports an access restriction, verification challenge, or repeated rate limiting,
collection stops without retrying the blocked request indefinitely. Saved records and the search
cursor are retained. The dashboard explains whether manual access restoration or a cooldown is
needed, and requires explicit confirmation before resuming. This application does not browse
Google Maps pages, solve challenges, or bypass access controls; resolve access manually in an
authorized browser or Google Cloud Console.

Google request safety limits count all API attempts made by this scraper (including retries,
location lookups, and optional photos): by default, at most 32 in any 24-hour window and 1,000 in
any 31-day window. These conservative rolling caps are based on the current global free-use cap
for the Enterprise + Atmosphere Places SKU. The saved job waits until budget is available, then
resumes automatically; the dashboard shows usage and offers a downloadable run summary. The
counter does not include usage by other apps or API clients in your Cloud project, so configure
Google Cloud API quotas for a project-wide hard limit. Pricing and free-use caps can change; verify
them in Google's [Places API usage and billing](https://developers.google.com/maps/documentation/places/web-service/usage-and-billing).

## 4. Classification rules (deterministic)

Order of checks: food truck → street food keywords → local-eatery keywords (khaja, bhojanalaya, dhaba,
bhatti) → Google primary type → other Google types → name keywords → **Other** (with a short description
such as "Dessert shop"). Uncertain means Other. Edit the lists at the top of `processor/classifier.py`.

## 5. If your form uses different wording

Field lookup is controlled by `FORM_FIELD_HINTS`, `FORM_FIELD_ATTRIBUTES`, `SUBMIT_BUTTON_HINTS` and
`SUCCESS_TEXT_HINTS` in `config.py`. Add your label/button wording there; no other code changes are needed.
The map-marker check uses `MARKER_SELECTOR` in `.env`. If your map library draws markers differently,
set that selector (inspect the marker in your browser), or set `MARKER_CHECK=false`.

## 6. Testing without Google or your website

```bash
python -m pytest -q tests           # classifier, API restrictions, persistence, browser flow, review mode, site-down
python main.py mock-site            # fake add-place page on port 5173 (stop your real site first)
```
Setting `USE_SAMPLE_DATA=true` uses five **fictional** sample places instead of Google. Testing only.

## 7. Google terms and limits

* Only the official API is used; no CAPTCHA bypassing. Respect Google's terms, quotas and pricing.
* Text Search returns at most 60 results per query; use more categories/locations for more coverage.
* Image URLs (`FETCH_IMAGES=true`) cost extra requests and Google photo links are temporary; displaying
  photos requires attribution under Google's terms. Review this before using them publicly.
* Do not store/cache Google content longer than the terms allow.

## 8. Project layout

```
main.py  config.py  pipeline.py  logger.py  requirements.txt  .env.example
scraper/     google_maps.py  extractor.py  search_manager.py  sample_data.json
processor/   classifier.py  data_processor.py  validator.py
automation/  browser.py  form_filler.py  submission.py
database/    database.py  models.py
dashboard/   app.py
tests/       unit + end-to-end tests, mock_site/ (test fixture only)
logs/  data/ (created at runtime: scraper.log, runner.log, scraper.db, screenshots)
```
