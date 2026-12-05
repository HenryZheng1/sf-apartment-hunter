"""Pull public San Francisco datasets through the SODA JSON API. Run once.

    python -m data.scripts.pull_datasf [--max-rows N]

Saves data/raw/{evictions,complaints,incidents}_{date}.json. No key needed; SOCRATA_APP_TOKEN
only raises the rate limit.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
BASE = os.environ.get("DATASF_BASE", "https://data.sfgov.org").rstrip("/")
PAGE = 50000

# name -> (dataset id, date column, years back, columns to keep)
DATASETS = {
    "evictions": ("5cei-gny5", "file_date", 10, "eviction_id,address,file_date"),
    "complaints": ("gm2e-bten", "date_filed", 5, "complaint_number,date_filed,street_number,street_name,street_suffix,zip_code,complaint_description,status"),
    # Incident locations are snapped to intersections. Keep lat/lon, category and date only.
    "incidents": ("wg3w-h783", "incident_date", 1, "incident_date,incident_category,latitude,longitude"),
}


def pull(name: str, max_rows: int | None) -> list[dict]:
    dataset, date_col, years, select = DATASETS[name]
    since = (date.today() - timedelta(days=365 * years)).isoformat()
    where = f"{date_col} >= '{since}T00:00:00'" + (" AND latitude IS NOT NULL" if name == "incidents" else "")
    headers = {"X-App-Token": os.environ["SOCRATA_APP_TOKEN"]} if os.environ.get("SOCRATA_APP_TOKEN") else {}
    rows: list[dict] = []
    with httpx.Client(timeout=60, follow_redirects=True, headers=headers) as client:  # data.sfgov.org redirects to data.sf.gov
        while True:
            limit = min(PAGE, max_rows - len(rows)) if max_rows else PAGE
            r = client.get(f"{BASE}/resource/{dataset}.json",
                           params={"$select": select, "$where": where, "$order": ":id", "$limit": limit, "$offset": len(rows)})
            r.raise_for_status()
            page = r.json()
            rows += page
            print(f"  {name}: {len(rows)} rows")
            if len(page) < limit or (max_rows and len(rows) >= max_rows):
                return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-rows", type=int, default=None, help="stop early (for a quick test)")
    args = ap.parse_args()
    out_dir = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    out_dir = (out_dir if out_dir.is_absolute() else ROOT / out_dir) / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in DATASETS:
        rows = pull(name, args.max_rows)
        path = out_dir / f"{name}_{date.today().isoformat()}.json"
        path.write_text(json.dumps(rows))
        print(f"[ok] {name}: {len(rows)} rows -> {path}")


if __name__ == "__main__":
    main()
