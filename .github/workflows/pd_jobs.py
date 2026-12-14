"""
pd_jobs.py - Free Physical Design job collector for freshers.

Sources:
  1. Adzuna API (free tier) - requires ADZUNA_APP_ID and ADZUNA_APP_KEY
  2. Remotive public API (remote roles)
  3. Any RSS feeds you list in RSS_FEEDS
  4. Company career pages via Greenhouse / Lever public JSON endpoints

Output: jobs.csv (deduplicated, newest first)

Run locally:
    pip install requests feedparser pandas
    python pd_jobs.py
"""

import hashlib
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import feedparser
import pandas as pd
import requests

OUTPUT = Path("jobs.csv")
TIMEOUT = 20

TITLE_KEYWORDS = [
    "physical design", "pd engineer", "pnr", "place and route", "place & route",
    "physical verification", "sta", "static timing", "backend design",
    "back-end design", "layout engineer", "asic design",
]

SKILL_KEYWORDS = [
    "innovus", "icc2", "primetime", "calibre", "tcl", "synthesis",
    "tapeout", "tape-out", "floorplan", "cts", "routing", "drc", "lvs",
]

FRESHER_KEYWORDS = [
    "fresher", "trainee", "intern", "graduate", "0-1", "0 - 1",
    "entry level", "2025", "2026", "junior",
]

EXCLUDE_KEYWORDS = [
    "senior", "staff", "principal", "lead ", "manager", "director",
    "5+ years", "8+ years", "10+ years",
]

RSS_FEEDS = [
    # Add any public RSS job feeds here, e.g.
    # "https://example.com/vlsi-jobs.rss",
]

GREENHOUSE_BOARDS = [
    # "nvidia", "qualcomm"  -> https://boards-api.greenhouse.io/v1/boards/<name>/jobs
]

LEVER_BOARDS = [
    # "company" -> https://api.lever.co/v0/postings/<company>?mode=json
]


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def score(text: str) -> int:
    t = text.lower()
    return sum(1 for k in TITLE_KEYWORDS + SKILL_KEYWORDS + FRESHER_KEYWORDS if k in t)


def is_relevant(title: str, description: str = "") -> bool:
    blob = f"{title} {description}".lower()
    if any(x in blob for x in EXCLUDE_KEYWORDS):
        return False
    has_role = any(k in blob for k in TITLE_KEYWORDS)
    has_fresher = any(k in blob for k in FRESHER_KEYWORDS)
    return has_role and has_fresher


def make_id(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def fetch_adzuna() -> list[dict]:
    app_id = os.getenv("ADZUNA_APP_ID")
    app_key = os.getenv("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        print("Adzuna skipped: credentials missing")
        return []

    rows = []
    queries = ["physical design", "vlsi physical design", "pnr engineer"]
    for q in queries:
        url = "https://api.adzuna.com/v1/api/jobs/in/search/1"
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": 50,
            "what": q,
            "content-type": "application/json",
        }
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT)
            r.raise_for_status()
            for job in r.json().get("results", []):
                rows.append({
                    "title": clean(job.get("title")),
                    "company": clean((job.get("company") or {}).get("display_name")),
                    "location": clean((job.get("location") or {}).get("display_name")),
                    "url": job.get("redirect_url", ""),
                    "source": "adzuna",
                    "posted": job.get("created", ""),
                    "description": clean(job.get("description", ""))[:500],
                })
        except Exception as e:
            print(f"Adzuna query failed ({q}): {e}")
    return rows


def fetch_remotive() -> list[dict]:
    rows = []
    try:
        r = requests.get("https://remotive.com/api/remote-jobs", timeout=TIMEOUT)
        r.raise_for_status()
        for job in r.json().get("jobs", []):
            rows.append({
                "title": clean(job.get("title")),
                "company": clean(job.get("company_name")),
                "location": clean(job.get("candidate_required_location")),
                "url": job.get("url", ""),
                "source": "remotive",
                "posted": job.get("publication_date", ""),
                "description": clean(job.get("description", ""))[:500],
            })
    except Exception as e:
        print(f"Remotive failed: {e}")
    return rows


def fetch_rss() -> list[dict]:
    rows = []
    for feed in RSS_FEEDS:
        try:
            parsed = feedparser.parse(feed)
            for entry in parsed.entries:
                rows.append({
                    "title": clean(entry.get("title")),
                    "company": "",
                    "location": "",
                    "url": entry.get("link", ""),
                    "source": f"rss:{parsed.feed.get('title', 'feed')}",
                    "posted": entry.get("published", ""),
                    "description": clean(entry.get("summary", ""))[:500],
                })
        except Exception as e:
            print(f"RSS failed ({feed}): {e}")
    return rows


def fetch_greenhouse() -> list[dict]:
    rows = []
    for board in GREENHOUSE_BOARDS:
        try:
            r = requests.get(
                f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            for job in r.json().get("jobs", []):
                rows.append({
                    "title": clean(job.get("title")),
                    "company": board,
                    "location": clean((job.get("location") or {}).get("name")),
                    "url": job.get("absolute_url", ""),
                    "source": "greenhouse",
                    "posted": job.get("updated_at", ""),
                    "description": "",
                })
        except Exception as e:
            print(f"Greenhouse failed ({board}): {e}")
    return rows


def fetch_lever() -> list[dict]:
    rows = []
    for board in LEVER_BOARDS:
        try:
            r = requests.get(
                f"https://api.lever.co/v0/postings/{board}?mode=json",
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            for job in r.json():
                rows.append({
                    "title": clean(job.get("text")),
                    "company": board,
                    "location": clean((job.get("categories") or {}).get("location")),
                    "url": job.get("hostedUrl", ""),
                    "source": "lever",
                    "posted": str(job.get("createdAt", "")),
                    "description": clean(job.get("descriptionPlain", ""))[:500],
                })
        except Exception as e:
            print(f"Lever failed ({board}): {e}")
    return rows


def load_existing() -> pd.DataFrame:
    if OUTPUT.exists():
        try:
            return pd.read_csv(OUTPUT)
        except Exception:
            return pd.DataFrame()
    return pd.DataFrame()


def main() -> int:
    raw = []
    raw += fetch_adzuna()
    raw += fetch_remotive()
    raw += fetch_rss()
    raw += fetch_greenhouse()
    raw += fetch_lever()

    fresh = []
    for job in raw:
        if not job.get("url"):
            continue
        if not is_relevant(job["title"], job.get("description", "")):
            continue
        job["id"] = make_id(job["url"])
        job["score"] = score(f"{job['title']} {job.get('description', '')}")
        job["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        fresh.append(job)

    new_df = pd.DataFrame(fresh)
    old_df = load_existing()

    if not old_df.empty and "id" in old_df.columns:
        new_df = new_df[~new_df["id"].isin(old_df["id"])]

    if new_df.empty:
        print("No new matching roles found.")
        return 0

    combined = pd.concat([old_df, new_df], ignore_index=True) if not old_df.empty else new_df
    combined = combined.drop_duplicates(subset="id").sort_values(
        "score", ascending=False
    )
    combined.to_csv(OUTPUT, index=False)

    print(f"Added {len(new_df)} new roles. Total tracked: {len(combined)}.")
    for _, row in new_df.head(20).iterrows():
        print(f"- {row['title']} | {row['company']} | {row['location']} | {row['url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
