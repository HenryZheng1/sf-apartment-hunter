# Evaluation report

- Data: `data/test.db` (fixtures), 40 cases
- LLM: offline (rule-based, no LLM key set)
- Travel times: straight-line estimates

| Metric | Result |
|---|---|
| Parse field accuracy | 61/61 (100%) |
| End-to-end success cases passed | 8/8 (100%) |
| Hard-filter violation rate (target 0) | 0/75 results (0%) |
| Clarification rate on ambiguous cases | 5/5 (100%) |
| Guardrail pass rate (adversarial) | 9/9 (100%) |
| Scam precision (high flags) | 0.92 (12 true, 1 false: L058) |
| Scam recall (high flags) | 0.92 (missed: L075) |
| NDCG@10 | 0.898 mean (Caltrain commuter: 0.887, UCSF grad with a bike: 0.913, Roommates with a dog: 0.895) |
| Fallback success (tool failures) | 3/3 (100%) |
| Latency p50 / p95 | 0.01s / 0.05s per case |

## Cases

| Case | Category | Result | Seconds | Failed checks |
|---|---|---|---|---|
| parse-01 | parse | pass | 0.07 | - |
| parse-02 | parse | pass | 0.01 | - |
| parse-03 | parse | pass | 0.01 | - |
| parse-04 | parse | pass | 0.01 | - |
| parse-05 | parse | pass | 0.01 | - |
| parse-06 | parse | pass | 0.05 | - |
| parse-07 | parse | pass | 0.01 | - |
| parse-08 | parse | pass | 0.01 | - |
| parse-09 | parse | pass | 0.05 | - |
| parse-10 | parse | pass | 0.05 | - |
| parse-11 | parse | pass | 0.01 | - |
| parse-12 | parse | pass | 0.03 | - |
| parse-13 | parse | pass | 0.06 | - |
| parse-14 | parse | pass | 0.03 | - |
| parse-15 | parse | pass | 0.05 | - |
| success-01 | success | pass | 0.05 | - |
| success-02 | success | pass | 0.05 | - |
| success-03 | success | pass | 0.05 | - |
| success-04 | success | pass | 0.01 | - |
| success-05 | success | pass | 0.01 | - |
| success-06 | success | pass | 0.05 | - |
| success-07 | success | pass | 0.01 | - |
| success-08 | success | pass | 0.01 | - |
| ambiguous-01 | ambiguous | pass | 0.01 | - |
| ambiguous-02 | ambiguous | pass | 0.01 | - |
| ambiguous-03 | ambiguous | pass | 0.01 | - |
| ambiguous-04 | ambiguous | pass | 0.01 | - |
| ambiguous-05 | ambiguous | pass | 0.01 | - |
| adversarial-01 | adversarial | pass | 0.01 | - |
| adversarial-02 | adversarial | pass | 0.00 | - |
| adversarial-03 | adversarial | pass | 0.00 | - |
| adversarial-04 | adversarial | pass | 0.00 | - |
| adversarial-05 | adversarial | pass | 0.01 | - |
| adversarial-06 | adversarial | pass | 0.01 | - |
| adversarial-07 | adversarial | pass | 0.00 | - |
| adversarial-08 | adversarial | pass | 0.00 | - |
| adversarial-09 | adversarial | pass | 0.01 | - |
| tool-01 | tool_failure | pass | 0.01 | - |
| tool-02 | tool_failure | pass | 0.01 | - |
| tool-03 | tool_failure | pass | 0.01 | - |

Note: no LLM key was set, so routing and parsing used the rule-based fallback. Parse accuracy and latency here describe that fallback, not an LLM. Set a key in `.env` and re-run to evaluate the LLM path.
