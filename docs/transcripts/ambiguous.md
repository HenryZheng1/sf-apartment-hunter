# Transcript: ambiguous (ambiguous-01)

LLM: gemini / gemini-3.5-flash-lite

**User:** 1br between $4000 and $2000

**Agent** (clarify): I noticed your minimum price ($4,000) is above your maximum ($2,000). Which one should I use?

Filters: `{}`

Agent log:

- `input_guard` [ok, 0 ms] continue: ok
- `load_memory` [ok, 2 ms] profile: any listing; 0 recent messages
- `route` [ok, 869 ms] intent=search, confidence=1.00
- `parse_filters` [warn, 1186 ms] LLM failed (RateLimitError: Error code: 429); used rule-based parser. extracted {"min_price": 4000, "max_price": 2000, "beds": [1]}
- `validate` [warn, 0 ms] needs clarification: I noticed your minimum price ($4,000) is above your maximum ($2,000). Which one should I use?
- `output_guard` [ok, 0 ms] reply ids ok
- `respond` [ok, 3 ms] clarify; 0 tool calls; 2.1s
