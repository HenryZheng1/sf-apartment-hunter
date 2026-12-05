"""Rule-based scam scoring. Pure function of a listing row (+ median), so it runs at build
time and is re-checked at query time."""
from __future__ import annotations

import re

AUTO_HIGH = [
    (r"\b(wire transfer|wire (the|a|your|me)|western union|moneygram|zelle|venmo|cash ?app|gift ?cards?|crypto|bitcoin|btc|usdt)\b",
     "asks for wire / Zelle / Venmo / gift card / crypto payment"),
    (r"(deposit|payment|fee|rent|funds)\b.{0,50}\b(before|prior to)\b.{0,30}\b(view|viewing|tour|showing|seeing|visit)",
     "asks for payment before viewing"),
    (r"(owner|landlord|i am|i'm|we are|we're)\b.{0,50}\b(abroad|overseas|out of (the )?country|on a mission)", "owner says they are abroad"),
    (r"(can'?t|cannot|unable to|won'?t be able to|not able to)\b.{0,15}\b(show|let you (see|view|tour))", "says the unit can't be shown"),
    (r"keys?\b.{0,40}\b(by|via|through|in the) (mail|fedex|ups|courier|post)|(mail|ship|send)\w* (you )?(the )?keys?", "offers keys by mail"),
]
OFF_PLATFORM = r"(whatsapp|telegram|text (me )?only|email (me )?only|do not (call|use the (site|app|platform))|off[- ]platform|reply (only )?to my personal)"
URGENCY = r"(act (fast|now|quick)|won'?t last|must (rent|decide|commit|move) (today|now|immediately|asap)|urgent|hurry|today only|first to (pay|send)|many (people|applicants) (are )?interested)"
MGMT = r"(management|properties|property|realty|leasing|rentals|llc|inc\b|group)"
FREE_EMAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "proton.me", "protonmail.com", "icloud.com", "mail.com"}


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9@.]", "", (v or "").lower())


def different_contact(a: dict, b: dict) -> bool:
    """True if two rows show clearly different contact details."""
    for k in ("contact_email", "contact_phone"):
        if a.get(k) and b.get(k) and _norm(a[k]) != _norm(b[k]):
            return True
    return False


def score_listing(listing: dict, median: float | None) -> tuple[int, str, list[str]]:
    text = (listing.get("description") or "").lower()
    price = listing.get("price") or 0
    reasons: list[str] = []
    auto = False

    for pattern, why in AUTO_HIGH:
        if re.search(pattern, text):
            auto = True
            reasons.append(why)
    ratio = price / median if median else None

    points = 0
    # A very low price alone is a warning, not proof: below-market and older units are legitimately cheap.
    # It reaches "high" only together with another signal.
    if ratio is not None and ratio < 0.6:
        points += 3
        reasons.append(f"price is {ratio:.0%} of the area median for this size (+3)")
    elif ratio is not None and ratio < 0.8:
        points += 2
        reasons.append(f"price is {ratio:.0%} of the area median (+2)")
    dup = listing.get("dup_info") or {}
    for other in dup.get("others", []):
        diff_price = other.get("price") and abs(other["price"] - price) / max(price, 1) >= 0.15
        if different_contact(listing, other) or diff_price:
            points += 3
            reasons.append("same unit posted elsewhere with a different contact or price (+3)")
            break
    if dup.get("near_identical"):
        points += 3
        reasons.append("near-identical description posted under a different contact (+3)")
    email = (listing.get("contact_email") or "").lower()
    mgmt_free = bool(re.search(MGMT, (listing.get("contact_name") or "").lower())) and email.split("@")[-1] in FREE_EMAIL
    if re.search(OFF_PLATFORM, text) or mgmt_free:
        points += 1
        reasons.append("pushes off-platform or 'management company' on a free email domain (+1)")
    if re.search(URGENCY, text):
        points += 1
        reasons.append("urgency language (+1)")
    if not listing.get("photos"):
        points += 1
        reasons.append("no photos (+1)")

    level = "high" if auto or points >= 5 else "medium" if points >= 3 else "low"
    return points, level, reasons
