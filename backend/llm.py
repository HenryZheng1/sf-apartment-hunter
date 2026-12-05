"""Single LLM wrapper.

LLM_PROVIDER = gemini | anthropic | openai | claude-code   (default gemini: it has a free tier)
LLM_MODEL    = model id                                    (default per provider below)

claude-code needs no API key: it shells out to the locally installed, logged-in Claude Code CLI
(`claude -p`). It only works on a machine where that CLI is signed in, so it is for local use.

Structured outputs are validated against Pydantic schemas. If no key is configured, or a call
fails, the agent uses the rule-based functions at the bottom of this file instead of crashing.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Callable

from pydantic import BaseModel

from .models import NEIGHBORHOODS, ImportanceUpdate, ParsedQuery, Route, standardize_neighborhood

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4.1-mini", "gemini": "gemini-3.5-flash-lite", "claude-code": "haiku"}
KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"  # Gemini's OpenAI-compatible endpoint
TIMEOUT = 20.0


class LLMError(Exception):
    pass


def provider() -> str:
    p = os.environ.get("LLM_PROVIDER", "gemini").lower()
    if p == "claude-code":
        return p if shutil.which("claude") else "offline"
    return p if p in KEY_ENV and os.environ.get(KEY_ENV[p]) else "offline"


def model() -> str:
    return os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(provider(), "rules")


def describe() -> str:
    return "offline (rule-based, no LLM key set)" if provider() == "offline" else f"{provider()} / {model()}"


_clients: dict = {}


def _client():
    p = provider()
    if p not in _clients:
        if p == "anthropic":
            import anthropic
            _clients[p] = anthropic.Anthropic(timeout=TIMEOUT, max_retries=1)
        elif p in ("openai", "gemini"):
            import openai
            _clients[p] = openai.OpenAI(api_key=os.environ[KEY_ENV[p]], base_url=GEMINI_BASE if p == "gemini" else None,
                                        timeout=TIMEOUT, max_retries=1)
        else:
            raise LLMError("no LLM key configured")
    return _clients[p]


def _cli(system: str, messages: list[dict], schema: dict | None = None):
    """One call through the Claude Code CLI with every tool switched off. Returns text, or a dict when a schema is given."""
    prompt = messages[0]["content"] if len(messages) == 1 else "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages)
    cmd = ["claude", "-p", "--model", model(), "--tools", "", "--strict-mcp-config", "--setting-sources", "",
           "--disable-slash-commands", "--no-session-persistence", "--system-prompt", system, "--output-format", "json"]
    if schema:
        cmd += ["--json-schema", json.dumps(schema)]
    try:
        out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=TIMEOUT * 2, cwd=tempfile.gettempdir())
        r = json.loads(out.stdout)
    except Exception as e:
        raise LLMError(f"claude CLI: {type(e).__name__}: {e}"[:200]) from e
    if r.get("is_error") or (schema and r.get("structured_output") is None):
        raise LLMError(f"claude CLI: {str(r.get('result'))[:150]}")
    return r["structured_output"] if schema else (r.get("result") or "").strip()


def _reasoning() -> dict:
    """Gemini 4 models think before answering, which pushed single calls past the timeout here.
    The agent's calls are short parse/route/summarize jobs, so thinking is turned down (LLM_REASONING overrides)."""
    if provider() == "gemini" and model().startswith("gemini-4"):
        return {"reasoning_effort": os.environ.get("LLM_REASONING") or "none"}
    return {}


def _text_of(response) -> str:
    if response.stop_reason == "refusal":
        raise LLMError("model declined the request")
    return "".join(b.text for b in response.content if b.type == "text").strip()


def structured(schema: type[BaseModel], system: str, messages: list[dict]) -> BaseModel:
    """One call that returns a validated instance of `schema`."""
    try:
        if provider() == "claude-code":
            return schema.model_validate(_cli(system, messages, schema.model_json_schema()))
        if provider() == "anthropic":
            # Temperature is not sent: current Claude models reject non-default sampling parameters.
            r = _client().messages.parse(model=model(), max_tokens=2000, system=system, messages=messages,
                                         output_format=schema, output_config={"effort": "low"})
            if r.stop_reason == "refusal" or r.parsed_output is None:
                raise LLMError(f"no structured output (stop_reason={r.stop_reason})")
            return r.parsed_output
        tool = {"type": "function", "function": {"name": "emit", "description": f"Return a {schema.__name__}.",
                                                 "parameters": schema.model_json_schema()}}
        try:
            r = _client().chat.completions.create(model=model(), temperature=0, **_reasoning(), tools=[tool],
                                                  tool_choice={"type": "function", "function": {"name": "emit"}},
                                                  messages=[{"role": "system", "content": system}] + messages)
            return schema.model_validate_json(r.choices[0].message.tool_calls[0].function.arguments)
        except Exception:
            # Some OpenAI-compatible endpoints reject parts of a JSON schema in tool definitions.
            # Fall back to JSON mode with the schema in the prompt; Pydantic still validates the result.
            sys2 = f"{system}\n\nReply with one JSON object only, matching this JSON schema:\n{json.dumps(schema.model_json_schema())}"
            r = _client().chat.completions.create(model=model(), temperature=0, **_reasoning(), response_format={"type": "json_object"},
                                                  messages=[{"role": "system", "content": sys2}] + messages)
            return schema.model_validate_json(r.choices[0].message.content)
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(f"{type(e).__name__}: {e}"[:200]) from e


def text(system: str, messages: list[dict], max_tokens: int = 700) -> str:
    try:
        if provider() == "claude-code":
            return _cli(system, messages)
        if provider() == "anthropic":
            return _text_of(_client().messages.create(model=model(), max_tokens=max_tokens + 1500, system=system, messages=messages,
                                                      output_config={"effort": "low"}))
        r = _client().chat.completions.create(model=model(), temperature=0, **_reasoning(),
                                              max_tokens=max_tokens + (1500 if _reasoning() else 0),
                                              messages=[{"role": "system", "content": system}] + messages)
        return (r.choices[0].message.content or "").strip()
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(f"{type(e).__name__}: {e}"[:200]) from e


def tool_loop(system: str, messages: list[dict], tools: dict[str, tuple[str, type[BaseModel]]],
              execute: Callable[[str, dict], dict], max_calls: int = 4) -> str:
    """Bounded tool loop: the model may call the given tools up to max_calls times, then must answer."""
    calls = 0

    def run(name: str, args: dict) -> str:
        nonlocal calls
        calls += 1
        if calls > max_calls:
            return json.dumps({"error": "tool call limit reached; answer with what you have"})
        return json.dumps(execute(name, args), default=str)[:6000]

    try:
        if provider() == "claude-code":
            # The CLI has no custom tools here, so each step is a structured choice: call one tool, or answer.
            step = {"type": "object", "required": ["tool", "args", "answer"], "properties": {
                "tool": {"type": "string", "enum": list(tools) + ["none"]}, "args": {"type": "object"}, "answer": {"type": "string"}}}
            sys2 = (system + "\n\nYou can call these tools, one per step. Set `tool` and `args` to call one, "
                    "or set `tool` to \"none\" and put your final reply in `answer`.\n"
                    + "\n".join(f"- {n}: {d} Args schema: {json.dumps(s_.model_json_schema())}" for n, (d, s_) in tools.items()))
            msgs = list(messages)
            for _ in range(max_calls + 2):
                r = _cli(sys2, msgs, step)
                if r["tool"] == "none" or r["tool"] not in tools:
                    return r["answer"].strip()
                msgs.append({"role": "assistant", "content": json.dumps({"tool": r["tool"], "args": r["args"]})})
                msgs.append({"role": "user", "content": "TOOL RESULT: " + run(r["tool"], r["args"])})
            raise LLMError("tool loop did not finish")
        if provider() == "anthropic":
            defs = [{"name": n, "description": d, "input_schema": s.model_json_schema()} for n, (d, s) in tools.items()]
            msgs = list(messages)
            for _ in range(max_calls + 2):
                r = _client().messages.create(model=model(), max_tokens=3000, system=system, messages=msgs, tools=defs,
                                              output_config={"effort": "low"})
                if r.stop_reason != "tool_use":
                    return _text_of(r)
                msgs.append({"role": "assistant", "content": r.content})
                msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": b.id, "content": run(b.name, b.input)}
                                                         for b in r.content if b.type == "tool_use"]})
            raise LLMError("tool loop did not finish")
        defs = [{"type": "function", "function": {"name": n, "description": d, "parameters": s.model_json_schema()}} for n, (d, s) in tools.items()]
        msgs = [{"role": "system", "content": system}] + list(messages)
        for _ in range(max_calls + 2):
            m = _client().chat.completions.create(model=model(), temperature=0, **_reasoning(), messages=msgs, tools=defs).choices[0].message
            if not m.tool_calls:
                return (m.content or "").strip()
            msgs.append(m)
            for tc in m.tool_calls:
                msgs.append({"role": "tool", "tool_call_id": tc.id, "content": run(tc.function.name, json.loads(tc.function.arguments or "{}"))})
        raise LLMError("tool loop did not finish")
    except LLMError:
        raise
    except Exception as e:
        raise LLMError(f"{type(e).__name__}: {e}"[:200]) from e


# ---------------------------------------------------------------------------
# Rule-based fallback: used when no key is set or an LLM call fails.
# ---------------------------------------------------------------------------

_ID = re.compile(r"\b[LD]\d{3,6}\b")
_SEARCH_WORDS = re.compile(r"\$|\b\d+(\.\d+)?k\b|\bstudios?\b|\b\d\s*(br|bd|bed|bath|ba)\b|bedroom|apartment|\bapt\b|\brent|\bflat\b|\bcondo\b|"
                           r"neighbou?rhood|commut|\bmin(ute)?s?\b|\bnear\b|\bunder\b|cheap|budget|quiet|bright|sunny|parking|laundry|"
                           r"\bpets?\b|\bdogs?\b|\bcats?\b|place to live|looking for|find me|show me", re.I)
_REFINE_WORDS = re.compile(r"\b(actually|instead|also|change|make it|what about|how about|increase|raise|lower|drop|remove|add|allow|"
                           r"is fine|matters? (more|most|less)|more important|don'?t care|any neighbou?rhood)\b", re.I)


def offline_route(message: str, has_profile: bool, has_results: bool) -> Route:
    m = message.strip()
    low = m.lower()
    lid = (_ID.search(m) or [None])[0] if _ID.search(m) else None
    if re.search(r"\b(draft|write|compose)\b.*\b(inquiry|email|message|note)\b|\b(inquir|reach out|contact the)\w*", low):
        return Route(intent="draft_inquiry", confidence=0.9, listing_id=lid)
    if re.fullmatch(r"(hi|hello|hey|help|\?+)[.!? ]*", low) or re.search(r"what can you do|how does this work|how do you work|what do you do", low):
        return Route(intent="help", confidence=0.9)
    if has_results and (lid or re.search(r"\b(the|this|that) (first|second|third|top|cheapest) (one|listing|place)?|tell me (more )?about|"
                                         r"how (far|long)|evictions?|complaints?|crime|is it safe|building record|good deal|overpriced|fair price|worth it", low)):
        return Route(intent="listing_question", confidence=0.8, listing_id=lid)
    has_hood = any(re.search(rf"\b{re.escape(n.lower())}\b", low) for n in NEIGHBORHOODS)
    if _SEARCH_WORDS.search(low) or has_hood or (has_profile and _REFINE_WORDS.search(low)):
        return Route(intent="refine" if has_profile else "search", confidence=0.85)
    if len(low.split()) <= 3:
        return Route(intent="search", confidence=0.3)
    return Route(intent="out_of_scope", confidence=0.7)


def _money(tok: str, k: str | None) -> int | None:
    try:
        v = float(tok.replace(",", ""))
    except ValueError:
        return None
    v = v * 1000 if (k or v < 30) else v
    return int(v) if v >= 100 else None


_NUM = r"\$?\s?(\d[\d,]*(?:\.\d+)?)\s?(k\b)?"
_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_SOFT = ["bright", "sunny", "quiet", "peaceful", "modern", "charming", "spacious", "cozy", "pet friendly", "dog friendly", "cat friendly",
         "in-unit laundry", "laundry", "parking", "garage", "view", "views", "garden", "yard", "near a park", "park", "gym", "balcony",
         "deck", "roof deck", "hardwood", "natural light", "dishwasher", "safe", "walkable", "victorian", "loft", "bike storage"]
_IMPORTANCE = {"price": r"price|budget|cost|cheap\w*|rent", "commute": r"commut\w*|travel time", "safety": r"safety|safe|crime",
               "building": r"building( record)?|evictions?|complaints?", "semantic": r"vibe|style|feel"}


def offline_parse(message: str) -> ParsedQuery:
    """Regex extraction of filters from one message. Covers the common phrasings, not everything."""
    q = ParsedQuery()
    low = " " + message.lower() + " "

    # commute: "within 10 min of Caltrain", "20 minute bike ride to UCSF"
    c = re.search(r"(\d+)[\s-]*(?:min(?:ute)?s?)\b(?:\s+(walk|walking|bike|biking|drive|driving|transit|bus|train|commute|ride))?(?:\s+ride)?"
                  r"\s+(?:of|from|to)\s+(?:the\s+)?(.+?)(?=,|\.|;|\?|$| by | on foot| and | with | that | under | for )", low)
    if c:
        q.commute_max_minutes, q.commute_place = int(c.group(1)), c.group(3).strip()
        low = low.replace(c.group(0), " ")
    else:
        c2 = re.search(r"(?:allow\w*|within|up to|make it|commute of|commute under)\s+(\d+)[\s-]*min", low)
        if c2:
            q.commute_max_minutes = int(c2.group(1))
            low = low.replace(c2.group(0), " ")
    scope = message.lower()
    for words, mode in ((r"walk\w*|on foot", "walk"), (r"bik\w+|cycl\w+", "bike"), (r"driv\w+|by car", "drive"), (r"transit|muni|bart|bus|train", "transit")):
        if re.search(rf"\b(by|on)?\s*({words})\b", scope) and (q.commute_max_minutes or re.search(r"commut", scope)):
            q.commute_mode = mode
            break

    # price
    rng = re.search(rf"(?:between\s+)?{_NUM}\s*(?:-|–|to|and)\s*{_NUM}", low)
    if rng and (lo := _money(rng.group(1), rng.group(2) or rng.group(4))) and (hi := _money(rng.group(3), rng.group(4))) and lo >= 300:
        q.min_price, q.max_price = lo, hi
    else:
        mx = re.search(rf"(?:under|below|less than|up to|at most|no more than|max(?:imum)?(?: of| is)?|budget(?: of| is)?|cheaper than|<)\s*{_NUM}", low) \
            or re.search(rf"{_NUM}\s*(?:is fine|is ok(?:ay)?|max(?:imum)?|or less|or under|budget|tops)", low)
        mn = re.search(rf"(?:over|above|at least|more than|min(?:imum)?(?: of| is)?|>)\s*{_NUM}", low)
        if mx and (v := _money(mx.group(1), mx.group(2))):
            q.max_price = v
        if mn and (v := _money(mn.group(1), mn.group(2))):
            q.min_price = v

    # beds / baths
    beds = set()
    if re.search(r"\bstudios?\b", low):
        beds.add(0)
    for n in re.findall(r"(\d)\s*-?\s*(?:br|bd|bed|beds|bedroom|bedrooms)\b", low):
        beds.add(int(n))
    for w, n in _WORDNUM.items():
        if re.search(rf"\b{w}[\s-](?:bed|bedroom)s?\b", low):
            beds.add(n)
    if beds:
        q.beds = sorted(beds)
    b = re.search(r"(\d(?:\.5)?)\+?\s*-?\s*(?:ba|bath|baths|bathroom|bathrooms)\b", low)
    if b:
        q.min_baths = float(b.group(1))

    # neighborhoods (known names and aliases; unknown "in Xyz" names are kept so validation can ask)
    hoods, rest = [], low
    names = sorted(set(NEIGHBORHOODS) | {"soma", "fidi", "the mission", "the castro", "the haight", "the marina", "the sunset",
                                         "the richmond", "nopa", "cow hollow", "downtown"}, key=len, reverse=True)
    for n in names:
        if re.search(rf"\b{re.escape(n.lower())}\b", rest):
            hoods.append(standardize_neighborhood(n))
            rest = re.sub(rf"\b{re.escape(n.lower())}\b", " ", rest)
    for m in re.finditer(r"\b(?:in|around) (?:the )?([A-Z][\w']+(?: [A-Z][\w']+){0,2})", message):
        name = m.group(1)
        if not standardize_neighborhood(name) and name.lower() not in ("sf", "san francisco", "the city") and name.lower() in rest:
            hoods.append(name)
    if hoods:
        q.neighborhoods = list(dict.fromkeys(hoods))

    soft = [w for w in _SOFT if re.search(rf"\b{re.escape(w)}\b", low)]
    soft = [w for w in soft if not any(w != o and w in o for o in soft)]
    if soft:
        q.soft = ", ".join(soft)

    imp = {}
    for comp, pat in _IMPORTANCE.items():
        if re.search(rf"\b({pat})\b[^.]*\b(matters? (the )?most|most important|top priority|is key|really important)|"
                     rf"(care most about|prioriti[sz]e|most important (thing )?is)[^.]*\b({pat})\b", low):
            imp[comp] = "high"
        elif re.search(rf"(don'?t (really )?care (much )?about|doesn'?t matter|less important)[^.]*\b({pat})\b|\b({pat})\b[^.]*(doesn'?t matter|isn'?t important)", low):
            imp[comp] = "low"
    if imp:
        q.importance = ImportanceUpdate(**imp)

    if re.search(r"any neighbou?rhood|anywhere in (sf|the city)|any area", low):
        q.clear.append("neighborhoods")
    if re.search(r"(no|forget|drop|remove|ignore)( the)? commute", low):
        q.clear.append("commute")
    if re.search(r"any price|no budget|(forget|drop|remove)( the)? (price|budget)", low):
        q.clear += ["min_price", "max_price"]
    if 0 in beds and re.search(r"studio (with|that has) \d\s*(br|bed)", low):
        q.conflict = "a studio can't also have separate bedrooms"
    return q
