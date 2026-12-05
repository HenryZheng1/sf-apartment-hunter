"""The four agent tools plus the guarded dispatcher that every call goes through.

Each tool has a Pydantic argument schema. call_tool() adds the whitelist check, argument
validation, a 10 s timeout, one retry, a fallback, the per-turn caps, and an event log entry.
"""
from __future__ import annotations

import math
import os
import re
import time
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field

import httpx
from pydantic import BaseModel, Field, ValidationError

from . import db
from .guards import in_bay_area
from .memory import keyword_scores, semantic_scores
from .models import Filters, Mode
from .scam import score_listing

TOOL_TIMEOUT = 10.0
MAX_TOOL_CALLS = 8
TURN_SECONDS = 45.0
GOOGLE_MAX_ORIGINS = 100  # nearest candidates get real travel times; the rest are estimated

# Built-in geocoder for common SF destinations: name -> (lat, lon), with aliases.
PLACES: dict[str, tuple[float, float]] = {
    "Caltrain 4th & King": (37.7765, -122.3943),
    "Caltrain 22nd Street": (37.7575, -122.3925),
    "Financial District": (37.7946, -122.3999),
    "SoMa": (37.7785, -122.4056),
    "Mission": (37.7599, -122.4148),
    "UCSF Parnassus": (37.7631, -122.4586),
    "UCSF Mission Bay": (37.7679, -122.3924),
    "SF State": (37.7241, -122.4799),
    "USF": (37.7765, -122.4506),
    "City College": (37.7257, -122.4511),
    "UC Law SF": (37.7810, -122.4159),
    "Civic Center": (37.7793, -122.4193),
    "Union Square": (37.7880, -122.4075),
    "Embarcadero": (37.7929, -122.3969),
    "Salesforce Tower": (37.7897, -122.3972),
    "Ferry Building": (37.7955, -122.3937),
    "Golden Gate Park": (37.7694, -122.4862),
    "Presidio": (37.7989, -122.4662),
    "Chase Center": (37.7680, -122.3877),
    "Oracle Park": (37.7786, -122.3893),
    "SF General Hospital": (37.7557, -122.4046),
    "16th St Mission BART": (37.7650, -122.4197),
    "Montgomery BART": (37.7894, -122.4011),
}
_PLACE_ALIASES = {
    "caltrain": "Caltrain 4th & King", "4th and king": "Caltrain 4th & King", "4th & king": "Caltrain 4th & King",
    "caltrain station": "Caltrain 4th & King", "22nd street caltrain": "Caltrain 22nd Street", "22nd st caltrain": "Caltrain 22nd Street",
    "fidi": "Financial District", "downtown": "Financial District", "downtown sf": "Financial District",
    "south of market": "SoMa", "the mission": "Mission", "mission district": "Mission", "ucsf": "UCSF Parnassus",
    "parnassus": "UCSF Parnassus", "ucsf parnassus campus": "UCSF Parnassus", "ucsf mission bay campus": "UCSF Mission Bay",
    "sfsu": "SF State", "san francisco state": "SF State", "san francisco state university": "SF State",
    "university of san francisco": "USF", "ccsf": "City College", "uc hastings": "UC Law SF", "hastings": "UC Law SF",
    "city hall": "Civic Center", "salesforce": "Salesforce Tower", "salesforce park": "Salesforce Tower",
    "sf general": "SF General Hospital", "zuckerberg sf general": "SF General Hospital", "ggp": "Golden Gate Park",
    "16th street bart": "16th St Mission BART", "16th st bart": "16th St Mission BART", "montgomery station": "Montgomery BART",
    "moscone": "SoMa", "moscone center": "SoMa", "the embarcadero": "Embarcadero", "ballpark": "Oracle Park",
}


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9& ]", " ", s.lower().replace(" and ", " & "))).strip()


_PLACE_INDEX = {_key(n): n for n in PLACES} | {_key(a): n for a, n in _PLACE_ALIASES.items()}


def lookup_place(place: str) -> tuple[str, float, float] | None:
    k = re.sub(r"^(the )?", "", _key(place))
    k = re.sub(r" (station|campus|stop)$", "", k) if k not in _PLACE_INDEX else k
    name = _PLACE_INDEX.get(k) or _PLACE_INDEX.get(k + " station")
    return (name, *PLACES[name]) if name else None


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def estimate_minutes(km: float, mode: str) -> float:
    """Straight-line fallback when there is no Google key or the API fails."""
    return {"walk": km / 5 * 60, "transit": km / 15 * 60 + 8, "bike": km / 15 * 60, "drive": km / 25 * 60}[mode]


# ---------- argument schemas ----------

class SearchArgs(BaseModel):
    filters: Filters


class CommuteArgs(BaseModel):
    place: str = Field(min_length=1, max_length=120)
    mode: Mode = "transit"
    listing_ids: list[str] = Field(min_length=1, max_length=5000)


class BuildingArgs(BaseModel):
    # The spec's get_building_record(listing_id), batched so 30 lookups count as one tool call.
    listing_ids: list[str] = Field(min_length=1, max_length=30)


class DealArgs(BaseModel):
    listing_ids: list[str] = Field(min_length=1, max_length=30)


# ---------- 1. search_listings ----------

def build_search_sql(f: Filters, level: str = "not_high") -> tuple[str, list]:
    """Parameterized SQL for the hard filters. Values only ever travel as bound parameters."""
    where, params = ["scam_level = 'high'" if level == "high" else "scam_level != 'high'"], []
    if f.min_price is not None:
        where.append("price >= ?"); params.append(f.min_price)
    if f.max_price is not None:
        where.append("price <= ?"); params.append(f.max_price)
    if f.beds:
        where.append(f"beds IN ({','.join('?' * len(f.beds))})"); params += f.beds
    if f.min_baths is not None:
        where.append("baths >= ?"); params.append(f.min_baths)
    if f.neighborhoods:
        where.append(f"neighborhood IN ({','.join('?' * len(f.neighborhoods))})"); params += f.neighborhoods
    return f"SELECT * FROM listings WHERE {' AND '.join(where)} ORDER BY price, id", params


def search_listings(args: SearchArgs, semantic: bool = True) -> dict:
    f = args.filters
    sql, params = build_search_sql(f)
    with db.connect() as c:
        rows = [db.row_to_listing(r) for r in c.execute(sql, params)]
        meds = {(m["zip"], m["beds"]): (m["median"], m["n"]) for m in c.execute("SELECT * FROM medians")}
    out = []
    for l in rows:  # re-check the scam rules at query time
        m = meds.get((l["zip"], l["beds"]))
        m = m if m and m[1] >= 3 else meds.get(("*", l["beds"]))
        l["scam_score"], l["scam_level"], l["scam_reasons"] = score_listing(l, m[0] if m else None)
        if l["scam_level"] != "high":
            out.append(l)
    note = ""
    if f.soft and out:
        try:
            if not semantic:
                raise RuntimeError("semantic search disabled")
            scores = semantic_scores(f.soft, out)
        except Exception as e:
            scores, note = keyword_scores(f.soft, out), f"keyword match used ({type(e).__name__})"
        for l in out:
            l["semantic"] = scores.get(l["id"], 0.0)
    return {"listings": out, "note": note}


def flagged_listings(f: Filters, limit: int = 20) -> list[dict]:
    """High-risk listings that otherwise match the filters, for the Flagged tab."""
    sql, params = build_search_sql(f, level="high")
    with db.connect() as c:
        return [db.row_to_listing(r) for r in c.execute(sql + " LIMIT ?", params + [limit])]


# ---------- 2. get_commute ----------

def geocode_google(query: str) -> tuple[float, float] | None:
    key = os.environ.get("GOOGLE_MAPS_API_KEY")
    if not key:
        return None
    r = httpx.get("https://maps.googleapis.com/maps/api/geocode/json", timeout=8,
                  params={"address": query, "key": key, "bounds": "36.9,-123.2|38.9,-121.2", "region": "us"})
    r.raise_for_status()
    results = r.json().get("results") or []
    if not results:
        return None
    loc = results[0]["geometry"]["location"]
    return loc["lat"], loc["lng"]


def geocode_census(query: str) -> tuple[float, float] | None:
    """Free US Census geocoder, no key. Street addresses only ("1390 Market St"), assumed to be in San Francisco
    unless the text names a city. Used when there is no Google key or Google finds nothing."""
    if not re.match(r"\s*\d+\s+\w", query):
        return None
    address = query if "," in query else f"{query}, San Francisco, CA"
    try:
        r = httpx.get("https://geocoding.geo.census.gov/geocoder/locations/onelineaddress", timeout=8,
                      params={"address": address, "benchmark": "Public_AR_Current", "format": "json"})
        r.raise_for_status()
        matches = r.json()["result"]["addressMatches"]
    except Exception:
        return None
    return (matches[0]["coordinates"]["y"], matches[0]["coordinates"]["x"]) if matches else None


def routes_matrix(origins: list[tuple[float, float]], dest: tuple[float, float], mode: str) -> list[float | None]:
    """Minutes from each origin to dest via the Google Routes API route matrix."""
    def wp(lat, lon):
        return {"waypoint": {"location": {"latLng": {"latitude": lat, "longitude": lon}}}}
    r = httpx.post("https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix", timeout=8,
                   headers={"X-Goog-Api-Key": os.environ["GOOGLE_MAPS_API_KEY"], "X-Goog-FieldMask": "originIndex,duration,condition"},
                   json={"origins": [wp(*o) for o in origins], "destinations": [wp(*dest)],
                         "travelMode": {"transit": "TRANSIT", "walk": "WALK", "bike": "BICYCLE", "drive": "DRIVE"}[mode]})
    r.raise_for_status()
    out: list[float | None] = [None] * len(origins)
    for el in r.json():
        if el.get("condition") == "ROUTE_EXISTS" and el.get("duration"):
            out[el.get("originIndex", 0)] = float(el["duration"].rstrip("s")) / 60
    return out


def resolve_place(place: str, use_api: bool = True) -> tuple[str, float, float] | None:
    """Built-in table, then cache, then Google, then the free Census geocoder for street addresses. The result must fall inside the Bay Area box."""
    hit = lookup_place(place)
    if hit:
        return hit
    q = _key(place)
    with db.connect() as c:
        row = c.execute("SELECT lat, lon FROM geocode_cache WHERE query=?", (q,)).fetchone()
    loc = (row["lat"], row["lon"]) if row else None
    if not loc and use_api:
        loc = geocode_google(f"{place}, San Francisco Bay Area, CA") or geocode_census(place)
    if not loc or not in_bay_area(*loc):
        return None
    if not row:
        with db.connect() as c:
            c.execute("INSERT OR REPLACE INTO geocode_cache VALUES (?,?,?)", (q, loc[0], loc[1]))
    return (place.strip(), loc[0], loc[1])


def get_commute(args: CommuteArgs, use_api: bool = True) -> dict:
    resolved = resolve_place(args.place, use_api)
    if not resolved:
        return {"error": "can't find that place", "place": args.place}
    name, plat, plon = resolved
    listings = db.get_listings(args.listing_ids)
    with db.connect() as c:
        cached = {r["listing_id"]: r for r in c.execute("SELECT * FROM commute_cache WHERE place=? AND mode=?", (_key(name), args.mode))}
    minutes, todo = {}, []
    for l in listings:
        if l["id"] in cached and not (cached[l["id"]]["estimate"] and use_api and os.environ.get("GOOGLE_MAPS_API_KEY")):
            minutes[l["id"]] = {"minutes": cached[l["id"]]["minutes"], "estimate": bool(cached[l["id"]]["estimate"])}
        else:
            todo.append(l)
    if use_api and os.environ.get("GOOGLE_MAPS_API_KEY") and todo:
        todo.sort(key=lambda l: haversine_km(l["lat"], l["lon"], plat, plon))
        near = todo[:GOOGLE_MAX_ORIGINS]
        for s in range(0, len(near), 25):  # chunked: transit matrices are limited to 100 elements
            chunk = near[s:s + 25]
            for l, m in zip(chunk, routes_matrix([(l["lat"], l["lon"]) for l in chunk], (plat, plon), args.mode)):
                if m is not None:
                    minutes[l["id"]] = {"minutes": round(m, 1), "estimate": False}
    for l in todo:
        if l["id"] not in minutes:
            minutes[l["id"]] = {"minutes": round(estimate_minutes(haversine_km(l["lat"], l["lon"], plat, plon), args.mode), 1), "estimate": True}
    with db.connect() as c:
        c.executemany("INSERT OR REPLACE INTO commute_cache VALUES (?,?,?,?,?)",
                      [(l["id"], _key(name), args.mode, minutes[l["id"]]["minutes"], int(minutes[l["id"]]["estimate"])) for l in todo])
    return {"place": name, "lat": plat, "lon": plon, "mode": args.mode, "minutes": minutes}


# ---------- 3. get_building_record ----------

def _pct(sorted_vals: list, v) -> float:
    """Share of listings with a strictly lower value (0 = best)."""
    return round(bisect_left(sorted_vals, v) / max(len(sorted_vals), 1), 3)


def get_building_record(args: BuildingArgs) -> dict:
    with db.connect() as c:
        rows = c.execute("SELECT l.id, l.address_key ak, COALESCE(b.evictions_5y,0) e5, COALESCE(b.evictions_10y,0) e10, COALESCE(b.complaints_3y,0) co, "
                         "COALESCE(k.count_12m,0) cr FROM listings l LEFT JOIN buildings b ON b.address_key = l.address_key "
                         "LEFT JOIN crime_counts k ON k.listing_id = l.id").fetchall()
    e_all, c_all, k_all = sorted(r["e10"] for r in rows), sorted(r["co"] for r in rows), sorted(r["cr"] for r in rows)
    by_id = {r["id"]: r for r in rows}
    out = {}
    for lid in args.listing_ids:
        r = by_id.get(lid)
        if not r:
            continue
        if not r["ak"]:  # the listing gives no street address, so only the nearby-crime count is known
            out[lid] = {"crime_12m": r["cr"], "crime_pct": _pct(k_all, r["cr"]), "address_known": False,
                        "summary": f"no street address on the listing, so eviction and complaint records can't be matched; {r['cr']} crime reports within 250 m (12 mo)"}
            continue
        rec = {"evictions_5y": r["e5"], "evictions_10y": r["e10"], "complaints_3y": r["co"], "crime_12m": r["cr"],
               "eviction_pct": _pct(e_all, r["e10"]), "complaint_pct": _pct(c_all, r["co"]), "crime_pct": _pct(k_all, r["cr"])}
        rec["summary"] = (f"{r['e10']} eviction notice{'s' if r['e10'] != 1 else ''} on the block (10 yr), {r['co']} complaint{'s' if r['co'] != 1 else ''} (3 yr), "
                          f"{r['cr']} crime reports within 250 m (12 mo)")
        out[lid] = rec
    return {"records": out}


# ---------- 4. get_deal_rating ----------

DEAL_BAND = 0.10        # within 10% of the median counts as a fair price
DEAL_SUSPICIOUS = 0.60  # below 60% of the median the scam rules add a warning, so it is not called a deal
DEAL_MIN_COMPS = 3      # fewer comparable listings than this in the ZIP: compare citywide


def get_deal_rating(args: DealArgs) -> dict:
    """Compare each listing's rent with the median for the same bedroom count in its ZIP (or citywide)."""
    listings = db.get_listings(args.listing_ids)
    with db.connect() as c:
        meds = {(m["zip"], m["beds"]): (m["median"], m["n"]) for m in c.execute("SELECT * FROM medians")}
    out = {}
    for l in listings:
        m, scope = meds.get((l["zip"], l["beds"])), f"ZIP {l['zip']}"
        if not m or m[1] < DEAL_MIN_COMPS:
            m, scope = meds.get(("*", l["beds"])), "San Francisco"
        if not m or not m[0]:
            out[l["id"]] = {"label": "unknown", "summary": "not enough comparable listings to rate the price"}
            continue
        median, n = m
        diff = l["price"] / median - 1
        if l["price"] < DEAL_SUSPICIOUS * median or l.get("scam_level") == "high":
            label = "suspicious"
        elif diff <= -DEAL_BAND:
            label = "good"
        elif diff >= DEAL_BAND:
            label = "high"
        else:
            label = "fair"
        size = "studio" if l["beds"] == 0 else f"{l['beds']}BR"
        where = f"the typical {size} in {scope} (median ${median:,.0f}, {n} listings)"
        text = f"about the same as {where}" if abs(diff) < 0.005 else f"{abs(diff):.0%} {'below' if diff < 0 else 'above'} {where}"
        if label == "suspicious":
            text += "; a price this low can mean a below-market unit or a scam, so verify it before paying anything"
        rec = {"label": label, "pct_vs_median": round(diff, 3), "median": round(median), "comparables": n, "scope": scope, "summary": text}
        if l.get("sqft"):
            rec["price_per_sqft"] = round(l["price"] / l["sqft"], 2)
        out[l["id"]] = rec
    return {"ratings": out}


# ---------- guarded dispatcher ----------

TOOLS = {
    "search_listings": (SearchArgs, search_listings, lambda a: search_listings(a, semantic=False)),
    "get_commute": (CommuteArgs, get_commute, lambda a: get_commute(a, use_api=False)),
    "get_building_record": (BuildingArgs, get_building_record, lambda a: {"records": {}, "note": "building records unavailable"}),
    "get_deal_rating": (DealArgs, get_deal_rating, lambda a: {"ratings": {}, "note": "deal ratings unavailable"}),
}


class CapReached(Exception):
    pass


@dataclass
class Turn:
    """Per-turn state: caps, deadline and the event log."""
    session_id: str
    started: float = field(default_factory=time.monotonic)
    tool_calls: int = 0
    events: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def log(self, node: str, summary: str, status: str = "ok", ms: float = 0):
        self.events.append(db.add_event(self.session_id, node, summary, status, int(ms)))

    def time_left(self) -> float:
        return TURN_SECONDS - (time.monotonic() - self.started)


_pool = ThreadPoolExecutor(max_workers=8)


def call_tool(turn: Turn, name: str, raw_args: dict) -> dict:
    """Run one whitelisted tool with validation, timeout, one retry, a fallback, and an event."""
    t0 = time.monotonic()
    if name not in TOOLS:
        turn.log(f"tool:{name}", "blocked: not a whitelisted tool", "error")
        return {"error": f"unknown tool {name}"}
    if turn.tool_calls >= MAX_TOOL_CALLS or turn.time_left() <= 0:
        turn.log(f"tool:{name}", "skipped: per-turn cap reached", "warn")
        raise CapReached(name)
    schema, fn, fallback = TOOLS[name]
    try:
        args = schema.model_validate(raw_args)
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
        turn.log(f"tool:{name}", f"rejected arguments: {msg}", "error", (time.monotonic() - t0) * 1000)
        return {"error": f"invalid arguments: {msg}"}
    turn.tool_calls += 1
    status, result, err = "ok", None, None
    for attempt in (1, 2):  # one retry
        try:
            result = _pool.submit(fn, args).result(timeout=min(TOOL_TIMEOUT, max(turn.time_left(), 1)))
            break
        except FutureTimeout:
            err = "timed out"
        except Exception as e:
            err = f"{type(e).__name__}: {e}"[:120]
    if result is None:
        status = "warn"
        try:
            result = fallback(args)
            result["fallback"] = True
            turn.notes.append(f"{name} fell back after an error ({err})")
        except Exception as e:
            turn.log(f"tool:{name}", f"failed, and fallback failed: {e}", "error", (time.monotonic() - t0) * 1000)
            return {"error": f"{name} failed"}
    turn.log(f"tool:{name}", _summarize(name, result) + (f" (fallback after: {err})" if err else ""), status, (time.monotonic() - t0) * 1000)
    return result


def _summarize(name: str, r: dict) -> str:
    if r.get("error"):
        return r["error"]
    if name == "search_listings":
        return f"{len(r['listings'])} listings pass the hard filters" + (f"; {r['note']}" if r.get("note") else "")
    if name == "get_commute":
        est = sum(1 for m in r["minutes"].values() if m["estimate"])
        return f"commute to {r['place']} by {r['mode']} for {len(r['minutes'])} listings" + (f" ({est} estimated)" if est else "")
    if name == "get_deal_rating":
        labels = [v["label"] for v in r.get("ratings", {}).values()]
        return f"deal ratings for {len(labels)} listings" + (f" ({labels.count('good')} good, {labels.count('fair')} fair, {labels.count('high')} above typical)" if labels else "")
    return f"building records for {len(r.get('records', {}))} listings"
