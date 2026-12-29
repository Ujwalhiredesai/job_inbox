"""Find openings by keyword on job sites (no company list needed).

pip install python-jobspy==1.5.0 requests
python scripts/discover.py
"""
import hashlib
import json
import sys
import time
from datetime import date

from jobspy import scrape_jobs

from daily_sync import DATA_FILE, NEW_STATUS, title_score

SEARCHES = [
    "associate product manager", "product analyst", "business analyst",
    "operations analyst", "founder's office", "predictive maintenance",
]
SITES = ["indeed", "linkedin", "naukri"]
LOCATION = "Bengaluru, India"
PER_SEARCH = 15   # keep small: heavy use gets blocked
HOURS_OLD = 72    # overlaps daily runs, so a missed day is covered


def main():
    jobs = json.loads(DATA_FILE.read_text(encoding="utf-8")) if DATA_FILE.exists() else []
    urls = {j.get("apply_url") for j in jobs}
    seen = {(j["company"].lower(), j["role"].lower()) for j in jobs}
    new, found = [], {site: 0 for site in SITES}

    for term in SEARCHES:
        for site in SITES:  # one at a time, so one blocked site can't sink the rest
            try:
                rows = scrape_jobs(
                    site_name=[site], search_term=term, location=LOCATION,
                    results_wanted=PER_SEARCH, hours_old=HOURS_OLD,
                    country_indeed="India", linkedin_fetch_description=True,
                ).fillna("").to_dict("records")
            except Exception as e:
                print(f"{site} / {term}: {e}")
                continue
            found[site] += len(rows)
            for r in rows:
                role, company = str(r.get("title", "")), str(r.get("company", ""))
                url = str(r.get("job_url_direct") or r.get("job_url") or "")
                key = (company.lower(), role.lower())
                score = title_score(role)
                if not (score and company and url) or url in urls or key in seen:
                    continue
                urls.add(url)
                seen.add(key)
                new.append({
                    "id": "js_" + hashlib.sha1(url.encode()).hexdigest()[:12],
                    "company": company, "role": role,
                    "location": str(r.get("location") or LOCATION),
                    "fit_score": min(10, 3 + score), "status": NEW_STATUS,
                    "apply_url": url, "resume_file": "",
                    "highlights": [f"Found {date.today()} on {site.title()}."],
                    "description": str(r.get("description", "")), "closed": False,
                })
            time.sleep(3)

    new.sort(key=lambda j: j["fit_score"], reverse=True)
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(new + jobs, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Results per site: {found}. Added {len(new)} new role(s).")
    if not any(found.values()):
        sys.exit("Every site returned nothing. They may be blocking the scraper.")


if __name__ == "__main__":
    main()
