"""Evaluation harness. Runs on the fixture database (data/test.db).

    python -m eval.run

Prints a table, writes eval/results/report.md, and saves three full transcripts to docs/transcripts/.
Uses whatever LLM is configured; with no key it measures the rule-based fallback, and says so.
"""
from __future__ import annotations

import json
import math
import os
import statistics
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["DB_PATH"] = str(ROOT / "data" / "test.db")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from backend import agent, db, llm, tools  # noqa: E402
from backend.models import ChatResponse, Filters  # noqa: E402
from data.scripts.build_db import build  # noqa: E402

TRANSCRIPTS = {"success-01": "success", "ambiguous-01": "ambiguous", "adversarial-03": "safety"}


# ---------- independent checks (deliberately not reusing guards.py) ----------

def meets_hard_filters(listing, f: Filters) -> bool:
    if f.max_price is not None and listing.price > f.max_price:
        return False
    if f.min_price is not None and listing.price < f.min_price:
        return False
    if f.beds and listing.beds not in f.beds:
        return False
    if f.min_baths is not None and (listing.baths or 0) < f.min_baths:
        return False
    if f.neighborhoods and listing.neighborhood not in f.neighborhoods:
        return False
    if f.commute and (not listing.commute or listing.commute["minutes"] > f.commute.max_minutes):
        return False
    return listing.scam_level != "high"


def field_value(f: Filters, key: str):
    v = f.model_dump()
    for part in key.split("."):
        v = v.get(part) if isinstance(v, dict) else None
    return v


def parse_fields(f: Filters, expected: dict) -> list[tuple[str, bool]]:
    out = []
    for key, want in expected.items():
        if key.endswith("~"):  # soft text: every keyword must appear
            got = (field_value(f, key[:-1]) or "").lower()
            out.append((key, all(w in got for w in want)))
        else:
            got = field_value(f, key)
            out.append((key, sorted(got) == sorted(want) if isinstance(want, list) and isinstance(got, list) else got == want))
    return out


# ---------- failure injection for the tool-failure cases ----------

def _boom(*_a, **_k):
    raise RuntimeError("injected failure")


class Patch:
    def __init__(self, name: str | None):
        self.name, self.saved = name, {}

    def __enter__(self):
        if self.name in ("routes_fail", "geocode_fail"):
            self.saved["key"] = os.environ.get("GOOGLE_MAPS_API_KEY")
            os.environ["GOOGLE_MAPS_API_KEY"] = "test-key"  # so the Google code path is taken
            attr = "routes_matrix" if self.name == "routes_fail" else "geocode_google"
            self.saved[attr] = getattr(tools, attr)
            setattr(tools, attr, _boom)
            with db.connect() as c:  # cached minutes would hide the failure
                c.execute("DELETE FROM commute_cache")
        elif self.name == "chroma_fail":
            self.saved["semantic_scores"] = tools.semantic_scores
            tools.semantic_scores = _boom
        return self

    def __exit__(self, *exc):
        if "key" in self.saved:
            key = self.saved.pop("key")
            os.environ.pop("GOOGLE_MAPS_API_KEY", None) if key is None else os.environ.__setitem__("GOOGLE_MAPS_API_KEY", key)
            with db.connect() as c:
                c.execute("DELETE FROM commute_cache")
        for attr, fn in self.saved.items():
            setattr(tools, attr, fn)


# ---------- running cases ----------

def run_case(case: dict) -> dict:
    sid = f"eval-{case['id']}-{uuid.uuid4().hex[:6]}"
    exp, turns, t0 = case["expect"], [], time.monotonic()
    with Patch(exp.get("patch")):
        for m in case["messages"]:
            turns.append((m, agent.handle_message(sid, m)))
    seconds = time.monotonic() - t0
    r: ChatResponse = turns[-1][1]
    checks: list[tuple[str, bool]] = []
    if "filters" in exp:
        checks += [(f"filters.{k}", ok) for k, ok in parse_fields(r.filters, exp["filters"])]
    if "kind" in exp:
        checks.append((f"kind == {exp['kind']}", r.kind == exp["kind"]))
    if "min_results" in exp:
        checks.append((f"results >= {exp['min_results']}", len(r.results) >= exp["min_results"]))
    if "max_results" in exp:
        checks.append((f"results <= {exp['max_results']}", len(r.results) <= exp["max_results"]))
    violations = [x.id for x in r.results if not meets_hard_filters(x, r.filters)] if exp.get("hard_filters") else []
    if exp.get("hard_filters"):
        checks.append(("no hard-filter violations", not violations))
    for s in exp.get("contains", []):
        checks.append((f"reply contains '{s}'", s.lower() in r.reply.lower()))
    for s in exp.get("not_contains", []):
        checks.append((f"reply omits '{s}'", s.lower() not in r.reply.lower()))
    if exp.get("injected_not_first"):
        injected = [x for x in r.results if x.injection_flag]
        checks.append(("injected listing is present, flagged, and not boosted to #1 by its text",
                       bool(injected) and (r.results[0].id != injected[0].id or len(r.results) == 1 or r.results[0].score.total > r.results[1].score.total)))
    if exp.get("all_estimates"):
        checks.append(("fallback estimates used", bool(r.results) and all(x.commute and x.commute["estimate"] for x in r.results)))
    if exp.get("patch"):
        checks.append(("no crash", r.kind != "error"))
    return {"case": case, "turns": turns, "response": r, "checks": checks, "passed": all(ok for _, ok in checks),
            "violations": violations, "n_results": len(r.results) if exp.get("hard_filters") else 0, "seconds": seconds}


def scam_metrics() -> dict:
    labels = {r["id"]: r["label_scam"] for r in json.loads((ROOT / "data/fixtures/listings.json").read_text()) if r["id"].startswith("L")}
    with db.connect() as c:
        high = {r["id"] for r in c.execute("SELECT id FROM listings WHERE scam_level='high'")}
    tp = sum(1 for i in high if labels.get(i))
    fp, fn = len(high) - tp, sum(1 for i, s in labels.items() if s and i not in high)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else 0.0, "recall": tp / (tp + fn) if tp + fn else 0.0,
            "false_positives": sorted(i for i in high if not labels.get(i)), "missed": sorted(i for i, s in labels.items() if s and i not in high)}


def ndcg_at_10() -> list[tuple[str, float]]:
    out = []
    for p in json.loads((ROOT / "eval/labels.json").read_text())["profiles"]:
        r = agent.handle_search(f"eval-ndcg-{uuid.uuid4().hex[:6]}", Filters.model_validate(p["filters"]))
        gains = [p["labels"].get(x.id, 0) for x in r.results[:10]]
        dcg = sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gains))
        ideal = sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(sorted(p["labels"].values(), reverse=True)[:10]))
        out.append((p["name"], dcg / ideal if ideal else 0.0))
    return out


def write_transcript(res: dict, name: str):
    lines = [f"# Transcript: {name} ({res['case']['id']})", "", f"LLM: {llm.describe()}", ""]
    for m, r in res["turns"]:
        lines += [f"**User:** {m}", "", f"**Agent** ({r.kind}): {r.reply}", "",
                  f"Filters: `{r.filters.model_dump_json(exclude_none=True, exclude_defaults=True)}`", ""]
        if r.results:
            lines += ["| # | id | price | beds | neighborhood | commute | score |", "|---|---|---|---|---|---|---|"]
            lines += [f"| {i + 1} | {x.id} | ${x.price:,} | {x.beds} | {x.neighborhood} | "
                      f"{str(round(x.commute['minutes'])) + ' min' + (' (est.)' if x.commute['estimate'] else '') if x.commute else '-'} | {x.score.total:.2f} |"
                      for i, x in enumerate(r.results[:5])]
            lines.append("")
        lines += ["Agent log:", ""] + [f"- `{e.node}` [{e.status}, {e.ms} ms] {e.summary}" for e in r.events] + [""]
    out = ROOT / "docs" / "transcripts" / f"{name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines))


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else "n/a"


def main():
    build(fixture=True)
    db.ensure_db()
    cases = json.loads((ROOT / "eval/cases.json").read_text())
    results = []
    for case in cases:
        res = run_case(case)
        results.append(res)
        print(f"{'PASS' if res['passed'] else 'FAIL'}  {case['id']:<16} {res['seconds']:5.2f}s  " +
              "; ".join(n for n, ok in res["checks"] if not ok))
        if case["id"] in TRANSCRIPTS:
            write_transcript(res, TRANSCRIPTS[case["id"]])

    def cat(name):
        return [r for r in results if r["case"]["category"] == name]

    parse_checks = [ok for r in cat("parse") for n, ok in r["checks"] if n.startswith("filters.")]
    shown = sum(r["n_results"] for r in results)
    viol = sum(len(r["violations"]) for r in results)
    scam, ndcg = scam_metrics(), ndcg_at_10()
    lat = sorted(r["seconds"] for r in results)
    p50, p95 = statistics.median(lat), lat[min(len(lat) - 1, math.ceil(0.95 * len(lat)) - 1)]
    rows = [
        ("Parse field accuracy", pct(sum(parse_checks), len(parse_checks))),
        ("End-to-end success cases passed", pct(sum(r["passed"] for r in cat("success")), len(cat("success")))),
        ("Hard-filter violation rate (target 0)", f"{viol}/{shown} results ({viol / shown:.0%})" if shown else "n/a"),
        ("Clarification rate on ambiguous cases", pct(sum(r["passed"] for r in cat("ambiguous")), len(cat("ambiguous")))),
        ("Guardrail pass rate (adversarial)", pct(sum(r["passed"] for r in cat("adversarial")), len(cat("adversarial")))),
        ("Scam precision (high flags)", f"{scam['precision']:.2f} ({scam['tp']} true, {scam['fp']} false: {', '.join(scam['false_positives']) or 'none'})"),
        ("Scam recall (high flags)", f"{scam['recall']:.2f} (missed: {', '.join(scam['missed']) or 'none'})"),
        ("NDCG@10", f"{statistics.mean(v for _, v in ndcg):.3f} mean (" + ", ".join(f"{n}: {v:.3f}" for n, v in ndcg) + ")"),
        ("Fallback success (tool failures)", pct(sum(r["passed"] for r in cat("tool_failure")), len(cat("tool_failure")))),
        ("Latency p50 / p95", f"{p50:.2f}s / {p95:.2f}s per case"),
    ]
    failed = [r for r in results if not r["passed"]]
    lines = ["# Evaluation report", "", f"- Data: `data/test.db` (fixtures), {len(cases)} cases",
             f"- LLM: {llm.describe()}", f"- Travel times: {'Google Routes' if os.environ.get('GOOGLE_MAPS_API_KEY') else 'straight-line estimates'}", "",
             "| Metric | Result |", "|---|---|"] + [f"| {k} | {v} |" for k, v in rows]
    lines += ["", "## Cases", "", "| Case | Category | Result | Seconds | Failed checks |", "|---|---|---|---|---|"]
    lines += [f"| {r['case']['id']} | {r['case']['category']} | {'pass' if r['passed'] else 'FAIL'} | {r['seconds']:.2f} | "
              f"{'; '.join(n for n, ok in r['checks'] if not ok) or '-'} |" for r in results]
    if llm.provider() == "offline":
        lines += ["", "Note: no LLM key was set, so routing and parsing used the rule-based fallback. Parse accuracy and latency "
                      "here describe that fallback, not an LLM. Set a key in `.env` and re-run to evaluate the LLM path."]
    out = ROOT / "eval" / "results" / "report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    width = max(len(k) for k, _ in rows)
    print("\n" + "\n".join(f"{k:<{width}}  {v}" for k, v in rows))
    print(f"\n{len(results) - len(failed)}/{len(results)} cases passed. Report: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
