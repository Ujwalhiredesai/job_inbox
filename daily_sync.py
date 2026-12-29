"""Pull openings from Greenhouse, Lever and Ashby into data/jobs.json.

python scripts/daily_sync.py            # sync
python scripts/daily_sync.py --dry-run  # show matches, write nothing
"""
import html
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent  # works from any folder
DATA_FILE = ROOT / "data" / "jobs.json"

# (ats, company name, slug). The slug is the last part of the careers URL:
#   boards.greenhouse.io/SLUG or job-boards.greenhouse.io/SLUG  -> "greenhouse"
#   jobs.lever.co/SLUG                                          -> "lever"
#   jobs.ashbyhq.com/SLUG                                       -> "ashby"
COMPANIES = [
    # ("greenhouse", "Company Name", "slug"),
]

# keyword -> score. Whole words only, so "data" won't match "database".
ROLE_KEYWORDS = {
    "predictive maintenance": 5, "industrial ai": 5,
    "founder": 4, "founders": 4, "founder's": 4, "founder’s": 4,
    "chief of staff": 4, "business analyst": 4,
    "product": 3, "operations": 2, "analyst": 2, "data": 2, "associate": 1,
}
EXCLUDE_WORDS = [
    "senior", "sr", "staff", "principal", "director", "vp",
    "vice president", "head", "lead", "intern",  # drop "intern" if you want internships
]
CITY_WORDS = ["bengaluru", "bangalore", "india"]
NEW_STATUS = "New"  # change if your dashboard filters on another value


def has_word(text, word):
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) is not None


def title_score(title):
    t = title.lower()
    checked = t.replace("chief of staff", "")  # don't let "staff" reject this
    if any(has_word(checked, w) for w in EXCLUDE_WORDS):
        return 0
    return sum(s for kw, s in ROLE_KEYWORDS.items() if has_word(t, kw))


def location_ok(locations):
    for loc in (l.lower() for l in locations if l):
        if any(has_word(loc, c) for c in CITY_WORDS):
            return True
        # "Remote" or "Remote - APAC" pass; "Remote - US" does not
        rest = re.sub(r"\b(fully|remote|anywhere|global|worldwide|apac)\b|\W", "", loc)
        if not rest:
            return True
    return False


def plain(text):
    text = html.unescape(text or "")
    text = re.sub(r"(?i)<br\s*/?>|</(p|li|h\d|div)>", "\n", text)
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"<[^>]+>", "", text)).strip()


def get_json(url):
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch(ats, slug):
    """Return every posting on a board in one common shape."""
    if ats == "greenhouse":
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
        return [{
            "id": j["id"], "role": j.get("title", ""),
            "locations": [(j.get("location") or {}).get("name", "")]
                         + [o.get("name", "") for o in j.get("offices") or []
                            if "remote" not in (o.get("name") or "").lower()],
            "url": j.get("absolute_url", ""), "jd": plain(j.get("content")),
        } for j in data["jobs"]]
    if ats == "lever":
        data = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        out = []
        for j in data:
            cat = j.get("categories") or {}
            lists = "\n".join(f"{x.get('text', '')}\n{plain(x.get('content'))}"
                              for x in j.get("lists") or [])
            out.append({
                "id": j["id"], "role": j.get("text", ""),
                "locations": [cat.get("location", "")] + (cat.get("allLocations") or []),
                "url": j.get("hostedUrl", ""),
                "jd": "\n".join([j.get("descriptionPlain") or "", lists,
                                 j.get("additionalPlain") or ""]).strip(),
            })
        return out
    if ats == "ashby":
        data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        return [{
            "id": j.get("id") or j["jobUrl"].rstrip("/").split("/")[-1],
            "role": j.get("title", ""),
            "locations": [j.get("location", "")]
                         + [s.get("location", "") for s in j.get("secondaryLocations") or []],
            "url": j.get("jobUrl", ""), "jd": j.get("descriptionPlain") or "",
        } for j in data["jobs"] if j.get("isListed", True)]
    raise ValueError(f"unknown ATS: {ats}")


def to_record(ats, company, slug, job, score):
    prefix = {"greenhouse": "gh", "lever": "lv", "ashby": "ab"}[ats]
    years = re.search(r"(\d+)\s*(?:\+|-|–|to)?\s*\d*\s*\+?\s*years?\b[^.\n]{0,40}experience",
                      job["jd"], re.I)
    highlights = [f"Found {date.today().isoformat()} on {ats.title()}."]
    if years:
        highlights.append(f"JD mentions {years.group(1)}+ years (check the JD).")
    return {
        "id": f"{prefix}_{slug}_{job['id']}",
        "company": company,
        "role": job["role"],
        "location": next((l for l in job["locations"] if l), ""),
        "fit_score": min(10, 3 + score),  # keyword score, not a real fit assessment
        "status": NEW_STATUS,
        "apply_url": job["url"],
        "resume_file": f"data/resumes/{slug}_{job['id']}.pdf",
        "highlights": highlights,
        "prep_notes": "### What to prepare\n- Pending AI tailoring & JD breakdown.",
        "description": job["jd"],
        "closed": False,
    }


def main():
    dry_run = "--dry-run" in sys.argv
    jobs = json.loads(DATA_FILE.read_text(encoding="utf-8")) if DATA_FILE.exists() else []
    by_id = {j["id"]: j for j in jobs}
    urls = {j.get("apply_url") for j in jobs}
    new, failed = [], []

    for ats, company, slug in COMPANIES:
        try:
            postings = fetch(ats, slug)
            records = [to_record(ats, company, slug, p, 0) for p in postings]
        except Exception as e:
            failed.append(f"{company}: {e}")
            continue

        # Flag roles that have left the board; your status is never touched
        prefix = {"greenhouse": "gh", "lever": "lv", "ashby": "ab"}[ats] + f"_{slug}_"
        live = {r["id"] for r in records}
        for j in jobs:
            if j["id"].startswith(prefix):
                j["closed"] = j["id"] not in live

        matched = 0
        for p, r in zip(postings, records):
            score = title_score(p["role"])
            if not score or not location_ok(p["locations"]):
                continue
            matched += 1
            if r["id"] not in by_id and r["apply_url"] not in urls:
                r["fit_score"] = min(10, 3 + score)
                new.append(r)
                by_id[r["id"]] = r
                urls.add(r["apply_url"])
        print(f"{company}: {len(postings)} open, {matched} match")

    new.sort(key=lambda r: r["fit_score"], reverse=True)
    for r in new:
        print(f"  NEW [{r['fit_score']}] {r['company']} | {r['role']} | {r['location']}")

    if not dry_run:
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATA_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(new + jobs, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, DATA_FILE)  # a crash can't leave a half-written file

    print(f"{len(new)} new role(s).")
    if failed:
        sys.exit("Failed boards:\n" + "\n".join(failed))  # turns the Action red


if __name__ == "__main__":
    main()
