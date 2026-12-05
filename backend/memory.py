"""Memory: the preference profile, conversation memory, and Chroma retrieval."""
from __future__ import annotations

import re

from . import db
from .models import Filters, ParsedQuery

RECENT = 8  # messages that go into each LLM call


# ---------- preference profile ----------

def load_profile(session_id: str) -> Filters:
    """Read at the start of every turn. Lives in SQLite, so it survives restarts."""
    try:
        return Filters.model_validate(db.load_profile(session_id))
    except Exception:
        return Filters()


def save_profile(session_id: str, filters: Filters):
    db.save_profile(session_id, filters.model_dump(exclude_none=True))


def merge(profile: Filters, q: ParsedQuery, combine_soft: bool = False) -> tuple[dict, list[str]]:
    """Apply one message's extracted criteria on top of the profile. New values override old ones.
    Returns the raw merged dict (not yet validated) and notes about assumptions made."""
    raw, notes = profile.model_dump(exclude_none=True), []
    for k in ("min_price", "max_price", "beds", "min_baths", "neighborhoods"):
        v = getattr(q, k)
        if v is not None and v != []:
            raw[k] = v
    if q.soft:
        old = raw.get("soft")
        raw["soft"] = ", ".join(dict.fromkeys([*(old.split(", ") if old and combine_soft else []), *q.soft.split(", ")]))
    if q.commute_place or q.commute_max_minutes or q.commute_mode:
        c = dict(raw.get("commute") or {})
        if q.commute_place:
            c["place"] = q.commute_place
        if q.commute_max_minutes:
            c["max_minutes"] = q.commute_max_minutes
        if q.commute_mode:
            c["mode"] = q.commute_mode
        if c.get("place") and not c.get("max_minutes"):
            c["max_minutes"] = 30
            notes.append("I assumed a commute of up to 30 minutes")
        if c.get("place"):
            raw["commute"] = c
    if q.importance:
        raw["importance"] = {**raw.get("importance", {}), **q.importance.model_dump(exclude_none=True)}
    for k in q.clear:
        raw.pop({"price": "max_price", "budget": "max_price", "baths": "min_baths"}.get(k, k), None)
    return raw, notes


# ---------- conversation memory ----------

def context(session_id: str, profile: Filters) -> tuple[str, list[dict]]:
    """The profile as text plus the last 8 messages, ready for an LLM call."""
    msgs = [{"role": m["role"], "content": m["content"]} for m in db.recent_messages(session_id, RECENT)]
    while msgs and msgs[0]["role"] != "user":  # chat APIs want the first message to be the user's
        msgs.pop(0)
    return "Current saved search profile (JSON): " + profile.model_dump_json(exclude_none=True), msgs


def user_text(session_id: str) -> str:
    """Everything the user has typed recently: the only personal info a draft may use."""
    return "\n".join(m["content"] for m in db.recent_messages(session_id, RECENT * 2) if m["role"] == "user")


# ---------- retrieval ----------

_chroma: dict = {}


def _collection():
    name = db.collection_name()
    if name not in _chroma:
        import chromadb
        _chroma[name] = chromadb.PersistentClient(path=str(db.data_dir() / "chroma")).get_collection(name)
    return _chroma[name]


def semantic_scores(text: str, listings: list[dict]) -> dict[str, float]:
    """Similarity between the soft-preference text and each candidate that already passed the hard
    filters, from the embeddings stored in Chroma."""
    import numpy as np
    from chromadb.utils import embedding_functions
    got = _collection().get(ids=[l["id"] for l in listings], include=["embeddings"])
    q = np.asarray(embedding_functions.DefaultEmbeddingFunction()([text])[0], dtype="float32")
    m = np.asarray(got["embeddings"], dtype="float32")
    sims = (m @ q) / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)
    return {i: round(float(s), 4) for i, s in zip(got["ids"], sims)}


def keyword_scores(text: str, listings: list[dict]) -> dict[str, float]:
    """Fallback when Chroma is unavailable: share of preference words found in the description."""
    words = set(re.findall(r"[a-z]{4,}", text.lower()))
    return {l["id"]: (sum(w in l["description"].lower() for w in words) / len(words) if words else 0.0) for l in listings}
