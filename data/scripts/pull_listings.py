"""Pull San Francisco rental listings through Apify actors. Run once.

    python -m data.scripts.pull_listings [--limit N] [--only zillow]

Runs each actor in APIFY_ACTORS (comma-separated) and saves the raw items to
data/raw/{source}_{date}.json. Needs APIFY_TOKEN. Scraping is subject to each site's terms.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

TARGET = 2500  # listings per actor; 2-5k in total is plenty

# One input dict per actor. Actor input schemas differ and change: check the "Input" tab on each
# actor's Apify page before running, and adjust these. The source name becomes the file prefix.
# Zillow needs a search URL that carries ?searchQueryState=... ; this one is "San Francisco, for rent".
_ZILLOW_STATE = {
    "isMapVisible": True, "isListVisible": True, "usersSearchTerm": "San Francisco, CA",
    "mapBounds": {"west": -122.55, "east": -122.33, "south": 37.70, "north": 37.84},
    "regionSelection": [{"regionId": 20330, "regionType": 6}],
    "filterState": {"fr": {"value": True}, "fsba": {"value": False}, "fsbo": {"value": False}, "nc": {"value": False},
                    "cmsn": {"value": False}, "auc": {"value": False}, "fore": {"value": False}},
}

# `limit_key` names the input field that caps how many results the actor returns (and bills for).
ACTOR_CONFIG: dict[str, dict] = {
    "maxcopell/zillow-scraper": {
        "source": "zillow",
        "limit_key": "resultsLimit",
        # Search results are building cards without descriptions, contacts or units. This second actor
        # fetches each result's detail page, which has all three. Its output is what gets saved.
        "detail_actor": "maxcopell/zillow-detail-scraper",
        "detail_input": {"propertyStatus": "FOR_RENT", "extractBuildingUnits": "disabled"},
        "input": {
            "searchUrls": [{"url": "https://www.zillow.com/san-francisco-ca/rentals/?searchQueryState=" + quote(json.dumps(_ZILLOW_STATE, separators=(",", ":")))}],
            "extractionMethod": "PAGINATION_WITH_ZOOM_IN",
        },
    },
    # Craigslist posts have no street address or visible contact. The search covers the whole Bay Area;
    # build_db.py keeps only posts inside San Francisco.
    "solidcode/craigslist-scraper": {
        "source": "craigslist",
        "limit_key": "maxResults",
        "input": {"startUrls": [{"url": "https://sfbay.craigslist.org/search/sfc/apa"}], "includeDetails": True},
    },
    "memo23/apartments-cheerio-ppe": {
        "source": "apartments",
        "limit_key": "maxItems",
        "input": {"search": "San Francisco, CA", "includeMoreDetails": True, "removeDuplicates": True},
    },
    # Needs a paid Apify plan (proxy access). Mapped by expand_zumper() in build_db.py.
    "abotapi/zumper-scraper": {
        "source": "zumper",
        "limit_key": "maxListings",
        "input": {
            "mode": "search",
            "locations": ["San Francisco, CA"],
            "propertyCategory": "apartments",
            "fetchDetails": True,  # descriptions are needed for scam checks and semantic search
        },
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=TARGET, help="max listings per actor (each result is billed)")
    ap.add_argument("--max-usd", type=float, default=1.5, help="spending cap per actor run")
    ap.add_argument("--only", help="run just this source, e.g. zillow")
    args = ap.parse_args()
    token = os.environ.get("APIFY_TOKEN")
    actors = [a.strip() for a in os.environ.get("APIFY_ACTORS", "").split(",") if a.strip()]
    if not token or not actors:
        sys.exit("Set APIFY_TOKEN and APIFY_ACTORS in .env first (or use the fixtures: build_db.py --fixture).")
    from apify_client import ApifyClient
    client = ApifyClient(token)
    out_dir = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    out_dir = (out_dir if out_dir.is_absolute() else ROOT / out_dir) / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    for actor in actors:
        cfg = ACTOR_CONFIG.get(actor)
        if cfg and args.only and cfg["source"] != args.only:
            continue
        if not cfg:
            print(f"[skip] {actor}: add an entry to ACTOR_CONFIG at the top of this file")
            continue
        print(f"[run] {actor} ...")
        try:
            items = run_actor(client, actor, {**cfg["input"], cfg["limit_key"]: args.limit}, args.max_usd)
            if cfg.get("detail_actor") and items:
                work = out_dir / "_work"  # build_db.py only reads files directly in raw/
                work.mkdir(exist_ok=True)
                (work / f"{cfg['source']}_search_{date.today().isoformat()}.json").write_text(json.dumps(items))
                urls = list(dict.fromkeys(i["propertyUrl"] for i in items if i.get("propertyUrl")))
                print(f"[run] {cfg['detail_actor']} on {len(urls)} results ...")
                items = run_actor(client, cfg["detail_actor"], {**cfg["detail_input"], "startUrls": [{"url": u} for u in urls]}, args.max_usd)
        except Exception as e:
            print(f"[fail] {actor}: {e}")
            continue
        path = out_dir / f"{cfg['source']}_{date.today().isoformat()}.json"
        path.write_text(json.dumps(items))
        print(f"[ok] {actor}: {len(items)} items -> {path}")


def run_actor(client, actor: str, run_input: dict, max_usd: float) -> list[dict]:
    """Run one actor with a spending cap and return its dataset items."""
    run = client.actor(actor).call(run_input=run_input, logger=None, max_total_charge_usd=Decimal(str(max_usd)))
    if run.status != "SUCCEEDED":
        raise RuntimeError(f"run {run.status}: {run.status_message}")
    return list(client.dataset(run.default_dataset_id).iterate_items())


if __name__ == "__main__":
    main()
