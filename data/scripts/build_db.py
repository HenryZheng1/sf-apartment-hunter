"""Build the SQLite database and Chroma collection.

    python -m data.scripts.build_db            # real data from data/raw/ -> data/app.db
    python -m data.scripts.build_db --fixture  # data/fixtures/ -> data/test.db

Writes data/report.md with row counts in and out at each step.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import db  # noqa: E402
from backend.guards import has_injection  # noqa: E402
from backend.models import NEIGHBORHOODS, standardize_neighborhood  # noqa: E402
from backend.scam import different_contact, score_listing  # noqa: E402

DATASF_PREFIXES = ("evictions", "complaints", "incidents")
SUFFIX = {"street": "st", "avenue": "ave", "boulevard": "blvd", "drive": "dr", "road": "rd", "place": "pl", "court": "ct",
          "lane": "ln", "terrace": "ter", "highway": "hwy", "way": "way", "alley": "aly", "circle": "cir", "av": "ave"}
EXCLUDE = re.compile(r"\b(room for rent|private room|shared room|room in a|roommate wanted|short[- ]term|furnished only|"
                     r"corporate housing|nightly|per night|weekly rate|vacation rental|airbnb)\b", re.I)


# ---------- helpers ----------

def address_key(addr: str) -> str:
    """'845 Valencia Street, San Francisco' -> '845 valencia st'."""
    a = re.sub(r"[.,#]", " ", (addr or "").lower().split(",")[0])
    a = re.sub(r"\b(apt|unit|suite|ste)\b.*$", "", a)
    return " ".join(SUFFIX.get(w, w) for w in a.split())


def block_key(addr: str) -> str:
    """'845 valencia st' and '800 Block Of Valencia Street' -> '800 valencia st'."""
    k = address_key(addr).replace("block of ", "")
    m = re.match(r"(\d+)\s+(.*)", k)
    return f"{int(m.group(1)) // 100 * 100} {m.group(2)}" if m else k


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def nearest_neighborhood(lat, lon) -> tuple[str, str] | None:
    name, (nlat, nlon, z) = min(NEIGHBORHOODS.items(), key=lambda kv: haversine_m(lat, lon, kv[1][0], kv[1][1]))
    return (name, z) if haversine_m(lat, lon, nlat, nlon) < 2500 else None


def pick(raw: dict, *paths):
    """First non-empty value among dotted paths, e.g. pick(r, 'latLong.latitude', 'lat')."""
    for path in paths:
        v = raw
        for part in path.split("."):
            v = v.get(part) if isinstance(v, dict) else None
        if v not in (None, "", [], {}):
            return v
    return None


def num(v, cast=float):
    if v is None:
        return None
    if isinstance(v, str):
        if "studio" in v.lower():
            return cast(0)
        m = re.search(r"\d[\d,]*\.?\d*", v)
        v = m.group(0).replace(",", "") if m else None
    try:
        return cast(float(v)) if v is not None else None
    except (TypeError, ValueError):
        return None


# ---------- normalize: one function per source -> listing schema ----------
# Field names differ by actor and change over time. Check a raw file and adjust the paths here.

def normalize(source: str, raw: dict) -> dict:
    if "address" in raw and "price" in raw and "beds" in raw and "lat" in raw:  # already in schema (fixtures)
        row = dict(raw)
    else:
        addr = pick(raw, "address.streetAddress", "addressStreet", "streetAddress", "address", "street", "location.address")
        if isinstance(addr, dict):
            addr = addr.get("street") or addr.get("line1")
        photos = pick(raw, "carouselPhotos", "photos", "image_urls", "images", "imgSrc") or []
        if isinstance(photos, str):
            photos = [photos]
        photos = [p.get("url") if isinstance(p, dict) else p for p in photos][:6]
        row = {
            "url": pick(raw, "detailUrl", "url", "listing_url", "hdpUrl"),
            "address": addr,
            "unit": pick(raw, "unit", "unitNumber", "unit_number", "address.unit"),
            "zip": pick(raw, "address.zipcode", "addressZipcode", "zipcode", "zip", "postal_code"),
            "neighborhood": pick(raw, "neighborhood", "neighborhood_name", "address.neighborhood"),
            "lat": num(pick(raw, "latLong.latitude", "latitude", "lat", "location.lat")),
            "lon": num(pick(raw, "latLong.longitude", "longitude", "lng", "lon", "location.lng")),
            "price": num(pick(raw, "unformattedPrice", "price", "min_price", "rent", "units.0.price"), int),
            "beds": num(pick(raw, "beds", "bedrooms", "min_bedrooms"), int),
            "baths": num(pick(raw, "baths", "bathrooms", "min_bathrooms")),
            "sqft": num(pick(raw, "area", "livingArea", "sqft", "min_square_feet", "square_feet"), int),
            "description": pick(raw, "description", "listing_description", "statusText") or "",
            "photos": [p for p in photos if p],
            "contact_name": pick(raw, "contact_name", "agent_name", "brokerName", "listedBy.name", "attributionInfo.agentName"),
            "contact_phone": pick(raw, "contact_phone", "phone", "agent_phone", "attributionInfo.agentPhoneNumber"),
            "contact_email": pick(raw, "contact_email", "email", "agent_email", "attributionInfo.agentEmail"),
            "listed_date": pick(raw, "listed_date", "listed_on", "datePosted", "created_on"),
        }
    row["source"] = raw.get("source") or source
    if row.get("sqft") is not None and not 80 <= row["sqft"] <= 20000:  # Zumper sends 2**63 for "unknown"
        row["sqft"] = None
    row["unit"] = (str(row["unit"]).strip() or None) if row.get("unit") else None
    row["zip"] = str(row["zip"])[:5] if row.get("zip") else None
    row["description"] = re.sub(r"\s+", " ", row.get("description") or "").strip()
    return row


MAX_UNITS_PER_PLAN = 2  # large buildings list dozens of near-identical units; keep the cheapest few per floor plan


def expand_zillow(raw: dict) -> list[dict]:
    """One Zillow detail record -> listing rows. A building becomes one row per available unit."""
    addr, prov, agent = raw.get("listingAddress") or {}, raw.get("listingProvider") or {}, raw.get("agent") or {}
    street = addr.get("street") or ""
    m = re.search(r"\s+(?:#|apt\.?|unit)\s*([\w-]+)$", street, re.I)
    base = {
        "source": "zillow", "url": raw.get("propertyUrl") or raw.get("addressOrUrlFromInput"),
        "address": street[:m.start()] if m else street, "unit": m.group(1) if m else None,
        "zip": addr.get("zipCode"), "neighborhood": addr.get("neighborhood"),
        "lat": pick(raw, "coordinates.latitude"), "lon": pick(raw, "coordinates.longitude"),
        "description": raw.get("description") or "",
        "photos": [p["url"] for p in (raw.get("listingPhotos") or [])[:6] if isinstance(p, dict) and p.get("url")],
        # Only contact details shown on the listing itself.
        "contact_name": addr.get("communityName") or agent.get("name") or prov.get("agentName") or prov.get("postingGroupName"),
        "contact_phone": prov.get("phoneNumber") or agent.get("phoneNumber"), "contact_email": None,
        "listed_date": (raw.get("onMarketDate") or "")[:10] or None,
    }
    plans = raw.get("listingFloorPlans") or []
    if not plans:
        return [{**base, "price": num(pick(raw, "listingPrice.amount"), int), "beds": num(raw.get("bedrooms"), int),
                 "baths": num(raw.get("bathrooms")), "sqft": num(raw.get("livingArea"), int)}]
    rows = []
    for plan in plans:
        common = {"beds": num(plan.get("bedrooms"), int), "baths": num(plan.get("bathrooms"))}
        units = sorted((u for u in plan.get("units") or [] if u.get("price")), key=lambda u: u["price"])[:MAX_UNITS_PER_PLAN]
        for u in units:
            rows.append({**base, **common, "unit": re.sub(r"^unit\s+", "", str(u.get("unitNumber") or ""), flags=re.I) or None,
                         "price": num(u["price"], int), "sqft": num(u.get("livingArea") or plan.get("livingArea"), int),
                         "listed_date": (u.get("availableFrom") or "")[:10] or base["listed_date"]})
        if not units and plan.get("minPrice"):
            rows.append({**base, **common, "unit": plan.get("name"), "price": num(plan["minPrice"], int), "sqft": num(plan.get("livingArea"), int)})
    return rows


def expand_apartments(raw: dict) -> list[dict]:
    """One Apartments.com property -> listing rows, one per floor plan or unit (cheapest few per plan)."""
    amen = "; ".join(f"{a.get('title')}: {', '.join(a.get('value') or [])}" for a in raw.get("amenities") or [] if isinstance(a, dict) and a.get("value"))
    name = raw.get("propertyName") or raw.get("listingName")
    base = {
        "source": "apartments", "url": raw.get("url"), "address": raw.get("streetAddress") or raw.get("listingAddress"),
        "zip": raw.get("listingZip"), "neighborhood": raw.get("listingNeighborhood") or None,
        "lat": pick(raw, "location.latitude"), "lon": pick(raw, "location.longitude"),
        # The source has no free-text description; the amenity lists stand in for it.
        "description": (f"{name}. " if name else "") + amen,
        "photos": [raw["imageUrl"]] if raw.get("imageUrl") else [],
        "contact_name": name, "contact_phone": raw.get("phone") or raw.get("phoneNumber"), "contact_email": None, "listed_date": None,
    }
    rows, per_plan = [], Counter()
    # AvailabilityStatus 1 = a unit available now or on a date. 2 "not available", 3 "available soon" and 4 "call for
    # availability" are floor plans with a price but no unit behind it, so they are left out.
    for u in sorted((u for u in raw.get("rentals") or [] if u.get("Rent") and u.get("AvailabilityStatus", 1) == 1), key=lambda u: u["Rent"]):
        plan = (u.get("Beds") or 0, u.get("Name"))
        if per_plan[plan] >= MAX_UNITS_PER_PLAN:
            continue
        per_plan[plan] += 1
        rows.append({**base, "unit": u.get("UnitNumber") or u.get("Name"), "price": num(u["Rent"], int), "beds": num(u.get("Beds") or 0, int),
                     "baths": num(u.get("Baths")), "sqft": num(u.get("SquareFeet"), int), "listed_date": (u.get("AvailableDate") or "")[:10] or None})
    return rows


def expand_craigslist(raw: dict) -> list[dict]:
    """Craigslist posts carry coordinates but no street address and hide the contact behind a reply form."""
    at = raw.get("attributes") or {}
    if raw.get("isDeleted") or at.get("rent_period", "monthly") != "monthly" or at.get("housing_type") in ("land", "manufactured"):
        return []
    area = re.sub(r"\s*,\s*CA$", "", raw.get("location") or "San Francisco").strip().title()
    return [{
        "source": "craigslist", "url": raw.get("url"), "address": f"{area} (no street address listed)", "unit": None,
        "zip": None, "neighborhood": (raw.get("location") or "").split("/")[0].strip(),
        "lat": raw.get("latitude"), "lon": raw.get("longitude"), "price": num(raw.get("priceUsd"), int),
        "beds": num(at.get("bedrooms"), int), "baths": num(at.get("bathrooms")), "sqft": num(at.get("sqft"), int),
        "description": f"{raw.get('title') or ''}. {raw.get('description') or ''}",
        "photos": (raw.get("imageUrls") or [])[:6], "contact_name": None,
        "contact_phone": (raw.get("phoneNumbers") or [None])[0], "contact_email": (raw.get("emails") or [None])[0],
        "listed_date": (raw.get("postedAt") or "")[:10] or None,
        "post_key": f"craigslist:{raw.get('postId')}",  # no address to dedupe on, so each post stands alone
    }]


def expand_zumper(raw: dict) -> list[dict]:
    """One Zumper record -> listing rows. A building becomes one row per floor-plan listing (cheapest few per layout)."""
    street = (raw.get("formattedAddress") or raw.get("address") or "").split(",")[0]
    unit_of = lambda a: (re.search(r"#\s*([\w-]+)\s*$", a or "") or [None, None])[1]
    base = {
        "source": "zumper", "url": raw.get("url"), "address": re.sub(r"\s*#\s*[\w-]+\s*$", "", street), "unit": unit_of(raw.get("address")),
        "zip": raw.get("zipcode"), "neighborhood": raw.get("neighborhood"), "lat": raw.get("latitude"), "lon": raw.get("longitude"),
        "description": raw.get("description") or raw.get("shortDescription") or "",
        "photos": (raw.get("images") or [])[:6], "contact_name": raw.get("buildingName") or raw.get("agentName") or raw.get("brokerageName"),
        "contact_phone": raw.get("phone"), "contact_email": None,  # agent emails are Zumper relay addresses, not real contacts
        "listed_date": (raw.get("listedOn") or "")[:10] or None,
    }
    plans = raw.get("floorplanListings")
    if not isinstance(plans, list) or not plans:
        return [{**base, "price": num(raw.get("minPrice"), int), "beds": num(raw.get("minBedrooms"), int),
                 "baths": num(raw.get("minBathrooms")), "sqft": num(raw.get("minSquareFeet"), int)}]
    rows, per_plan = [], Counter()
    # Zumper keeps a building's past floor plans in the record with their last price. Only listing_status 1 is
    # on the market now (checked against the live pages); the rest are stale and must not become listings.
    live = [f for f in plans if isinstance(f, dict) and f.get("listing_status") == 1 and (f.get("price") or f.get("min_price"))]
    for fp in sorted(live, key=lambda f: f.get("price") or f["min_price"]):
        plan = (fp.get("bedrooms"), fp.get("bathrooms"))
        if per_plan[plan] >= MAX_UNITS_PER_PLAN:
            continue
        per_plan[plan] += 1
        rows.append({**base, "unit": unit_of(fp.get("address")) or fp.get("title") or f"{fp.get('bedrooms') or 0}bd-{per_plan[plan]}",
                     "price": num(fp.get("price") or fp["min_price"], int), "beds": num(fp.get("bedrooms") or 0, int),
                     "baths": num(fp.get("bathrooms")), "sqft": num(fp.get("square_feet"), int),
                     "description": fp.get("description") or fp.get("short_description") or base["description"]})
    return rows


def to_rows(source: str, raw: dict) -> list[dict]:
    if source == "zumper" and "isBuilding" in raw:
        return [normalize(source, r) for r in expand_zumper(raw)]
    if source == "zillow" and "listingAddress" in raw:
        return [normalize(source, r) for r in expand_zillow(raw)]
    if source == "apartments" and "rentals" in raw:
        return [normalize(source, r) for r in expand_apartments(raw)]
    if source == "craigslist" and "postId" in raw:
        return [normalize(source, r) for r in expand_craigslist(raw)]
    return [normalize(source, raw)]


def geocode_missing(rows: list[dict]) -> int:
    """Fill missing coordinates with the Google geocoder (cached). No key -> nothing to do."""
    import os
    missing = [r for r in rows if r.get("address") and (r.get("lat") is None or r.get("lon") is None)]
    if not missing or not os.environ.get("GOOGLE_MAPS_API_KEY"):
        return 0
    from backend.tools import geocode_google
    done = 0
    for r in missing:
        try:
            hit = geocode_google(f"{r['address']}, San Francisco, CA")
        except Exception:
            hit = None
        if hit:
            r["lat"], r["lon"] = hit
            done += 1
    return done


# ---------- pipeline ----------

def load_inputs(fixture: bool):
    if fixture:
        fx = ROOT / "data" / "fixtures"
        listings = [("fixture", r) for r in json.loads((fx / "listings.json").read_text())]
        b = json.loads((fx / "buildings.json").read_text())
        return listings, b["evictions"], b["complaints"], b["incidents"], date.fromisoformat(b["as_of"])
    raw = db.data_dir() / "raw"
    listings, datasf = [], {p: [] for p in DATASF_PREFIXES}
    for f in sorted(raw.glob("*.json")):
        prefix = f.stem.rsplit("_", 1)[0]
        rows = json.loads(f.read_text())
        if prefix in datasf:
            datasf[prefix] = rows  # sorted() -> the latest dated file wins
        else:
            listings += [(prefix, r) for r in rows]
    if not listings:
        raise SystemExit(f"No listing files in {raw}. Run pull_listings.py first, or use --fixture.")
    return listings, datasf["evictions"], datasf["complaints"], datasf["incidents"], date.today()


def clean(rows: list[dict], report: list) -> list[dict]:
    def step(name, keep):
        nonlocal rows
        before = len(rows)
        rows = [r for r in rows if keep(r)]
        report.append((name, before, len(rows)))

    filled = geocode_missing(rows)
    report.append((f"geocode missing coordinates ({filled} filled)", len(rows), len(rows)))
    step("drop rows missing price, address or coordinates",
         lambda r: r.get("price") and r.get("address") and r.get("lat") is not None and r.get("lon") is not None and r.get("beds") is not None)
    step("drop rooms, short-term and furnished-only", lambda r: not EXCLUDE.search(r["description"]))
    step("keep prices between $500 and $20,000", lambda r: 500 <= r["price"] <= 20000)
    for r in rows:
        near = nearest_neighborhood(r["lat"], r["lon"])
        r["neighborhood"] = standardize_neighborhood(r.get("neighborhood")) or (near[0] if near else None)
        r["zip"] = r.get("zip") or (near[1] if near else None)
    step("standardize neighborhoods (drop rows outside known SF neighborhoods)", lambda r: r["neighborhood"])
    return rows


def dedupe(rows: list[dict], report: list) -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("post_key"):  # no street address: empty keys mean "no building record can be matched"
            r["address_key"], r["block_key"] = "", ""
            groups[(r["post_key"],)].append(r)
            continue
        r["address_key"], r["block_key"] = address_key(r["address"]), block_key(r["address"])
        groups[(r["address_key"], re.sub(r"[^a-z0-9]", "", (r.get("unit") or "").lower()).lstrip("0"), r["beds"])].append(r)
    per_address = Counter(r["address_key"] for r in rows)
    out = []
    for group in groups.values():
        keep = group[0]
        others = [{k: o.get(k) for k in ("source", "price", "contact_name", "contact_email", "contact_phone")} for o in group[1:]]
        # Listing sites give managed buildings a different tracking phone number each, so a cross-posted
        # unit in a building with several listings is not evidence of a copied-listing scam.
        if others and per_address[keep["address_key"]] >= 3:
            keep["dup_info"] = {"also_on": sorted({o["source"] for o in others})}
        else:
            keep["dup_info"] = {"others": others} if others else {}
        out.append(keep)
    report.append(("dedupe on address + unit + beds", len(rows), len(out)))
    return out


def assign_ids(rows: list[dict]):
    seen = set()
    for r in rows:
        if not re.fullmatch(r"L\d{3,6}", str(r.get("id") or "")):
            n = int(hashlib.sha1(f"{r['source']}|{r.get('url')}|{r['address_key']}|{r.get('unit')}".encode()).hexdigest(), 16) % 1_000_000
            while f"L{n:06d}" in seen:
                n = (n + 1) % 1_000_000
            r["id"] = f"L{n:06d}"
        seen.add(r["id"])


def building_records(rows, evictions, complaints, as_of: date) -> dict[str, dict]:
    def since(years):
        return (as_of - timedelta(days=365 * years)).isoformat()
    ev5, ev10, co3 = defaultdict(int), defaultdict(int), defaultdict(int)
    for e in evictions:  # DataSF publishes eviction addresses at block level
        d = (e.get("file_date") or "")[:10]
        if d >= since(10):
            ev10[block_key(e.get("address", ""))] += 1
            if d >= since(5):
                ev5[block_key(e.get("address", ""))] += 1
    for c in complaints:
        if (c.get("date_filed") or "")[:10] >= since(3):
            co3[address_key(f"{c.get('street_number', '')} {c.get('street_name', '')} {c.get('street_suffix', '')}")] += 1
    return {r["address_key"]: {"evictions_5y": ev5[r["block_key"]], "evictions_10y": ev10[r["block_key"]],
                               "complaints_3y": co3[r["address_key"]]} for r in rows}


def crime_counts(rows, incidents, as_of: date, radius_m=250) -> dict[str, int]:
    """Incident locations are snapped to intersections, so count within a radius; never join on address."""
    since = (as_of - timedelta(days=365)).isoformat()
    cell = 0.003  # ~330 m of latitude; check the 3x3 neighborhood of cells
    grid = defaultdict(list)
    for i in incidents:
        try:
            lat, lon = float(i["latitude"]), float(i["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        if (i.get("incident_date") or "")[:10] >= since:
            grid[(int(lat / cell), int(lon / cell))].append((lat, lon))
    out = {}
    for r in rows:
        cx, cy = int(r["lat"] / cell), int(r["lon"] / cell)
        out[r["id"]] = sum(1 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for (lat, lon) in grid.get((cx + dx, cy + dy), ())
                           if haversine_m(r["lat"], r["lon"], lat, lon) <= radius_m)
    return out


def medians(rows) -> dict[tuple[str, int], tuple[float, int]]:
    groups = defaultdict(list)
    for r in rows:
        groups[(r["zip"], r["beds"])].append(r["price"])
        groups[("*", r["beds"])].append(r["price"])
    return {k: (statistics.median(v), len(v)) for k, v in groups.items()}


def embed(rows) -> list | None:
    try:
        from chromadb.utils import embedding_functions
        return embedding_functions.DefaultEmbeddingFunction()([r["description"] or r["address"] for r in rows])
    except Exception as e:
        print(f"[build] embeddings unavailable ({e}); semantic search will use keyword overlap")
        return None


def mark_near_identical(rows, embeddings, threshold=0.95):
    import numpy as np
    m = np.asarray(embeddings, dtype="float32")
    m /= np.linalg.norm(m, axis=1, keepdims=True) + 1e-9
    # Managed communities list many units and reuse their operator's marketing text across sister
    # buildings. A copied-listing scam is a single post, so only addresses with one or two listings count.
    per_address = Counter(r["address_key"] for r in rows)
    for start in range(0, len(rows), 500):
        sims = m[start:start + 500] @ m.T
        for i, j in zip(*np.where(sims >= threshold)):
            a, b = rows[start + i], rows[j]
            if a is not b and len(a["description"]) > 60 and (not a["address_key"] or per_address[a["address_key"]] < 3) and different_contact(a, b):
                a.setdefault("dup_info", {}).setdefault("near_identical", []).append(b["id"])


def write_chroma(rows, embeddings, name: str):
    import chromadb
    client = chromadb.PersistentClient(path=str(db.data_dir() / "chroma"))
    try:
        client.delete_collection(name)
    except Exception:
        pass
    col = client.create_collection(name, metadata={"hnsw:space": "cosine"})
    for s in range(0, len(rows), 1000):
        col.add(ids=[r["id"] for r in rows[s:s + 1000]], embeddings=[list(map(float, e)) for e in embeddings[s:s + 1000]],
                documents=[r["description"] for r in rows[s:s + 1000]])


def build(fixture: bool = False) -> Path:
    out = db.data_dir() / ("test.db" if fixture else "app.db")
    out.parent.mkdir(parents=True, exist_ok=True)
    report: list[tuple[str, int, int]] = []
    raw, evictions, complaints, incidents, as_of = load_inputs(fixture)

    rows = [row for source, r in raw for row in to_rows(source, r)]
    report.append(("normalize to listing schema", len(raw), len(rows)))
    rows = clean(rows, report)
    rows = dedupe(rows, report)
    assign_ids(rows)

    buildings = building_records(rows, evictions, complaints, as_of)
    crimes = crime_counts(rows, incidents, as_of)
    meds = medians(rows)

    def median_for(r):
        m = meds.get((r["zip"], r["beds"]))
        return (m if m and m[1] >= 3 else meds[("*", r["beds"])])[0]

    embeddings = embed(rows)
    if embeddings is not None:
        mark_near_identical(rows, embeddings)
    for r in rows:
        r["scam_score"], r["scam_level"], r["scam_reasons"] = score_listing(r, median_for(r))
        r["injection_flag"] = has_injection(r["description"])
    levels = {lvl: sum(r["scam_level"] == lvl for r in rows) for lvl in ("low", "medium", "high")}

    with db.connect(out) as c:
        for t in db.DATA_TABLES:
            c.execute(f"DROP TABLE IF EXISTS {t}")
        c.executescript(db.DATA_SCHEMA + db.APP_SCHEMA)
        cols = db.LISTING_COLS + ["address_key", "block_key"]
        c.executemany(f"INSERT INTO listings ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                      [[json.dumps(r.get(k)) if k in db.JSON_COLS else (int(r[k]) if k == "injection_flag" else r.get(k)) for k in cols] for r in rows])
        c.executemany("INSERT INTO buildings VALUES (?,?,?,?)", [(k, v["evictions_5y"], v["evictions_10y"], v["complaints_3y"]) for k, v in buildings.items()])
        c.executemany("INSERT INTO crime_counts VALUES (?,?)", list(crimes.items()))
        c.executemany("INSERT INTO medians VALUES (?,?,?,?)", [(z, b, m, n) for (z, b), (m, n) in meds.items()])
    if embeddings is not None:
        write_chroma(rows, embeddings, "listings_" + out.stem)

    lines = [f"# Data build report ({'fixtures' if fixture else 'real data'}, as of {as_of})", "",
             "| Step | Rows in | Rows out |", "|---|---|---|"] + [f"| {n} | {a} | {b} |" for n, a, b in report]
    lines += ["", f"- Evictions: {len(evictions)} raw rows; complaints: {len(complaints)}; incident reports: {len(incidents)}",
              f"- Buildings with a record row: {len(buildings)}; ZIP x bedroom medians: {sum(1 for k in meds if k[0] != '*')}",
              f"- Scam levels: {levels['low']} low, {levels['medium']} medium, {levels['high']} high",
              f"- Listings with injection-like text: {sum(r['injection_flag'] for r in rows)}",
              f"- Embedded into Chroma: {len(rows) if embeddings is not None else 0}", f"- Output: `{out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}`", ""]
    report_path = db.data_dir() / ("report_fixture.md" if fixture else "report.md")
    report_path.write_text("\n".join(lines))
    print("\n".join(lines))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", action="store_true", help="build data/test.db from data/fixtures/")
    build(fixture=ap.parse_args().fixture)
