# Twiggy Genie Evaluation Report

Generated: `2026-12-27 17:27:41 UTC`

## 1. Feasibility Oracle Audit (All 40 Intents vs Real Neon Dataset)

- **Total intents audited:** 40
- **Feasible (qualifying open dishes exist):** 17
- **Infeasible / requires clarification:** 23

| Oracle Classification | Count |
|---|---|
| `feasible` | 17 |
| `ambiguous_requires_clarification` | 6 |
| `infeasible_egg_blocked_by_egg_allergy` | 5 |
| `infeasible_chinese_all_contain_soy` | 4 |
| `infeasible_no_qualifying_dishes` | 2 |
| `infeasible_no_tree_nut_free_dessert_under_cap` | 2 |
| `infeasible_prawn_blocked_by_shellfish` | 1 |
| `infeasible_no_paneer_biryani_in_city` | 1 |
| `restaurant_not_found:Spice House 7` | 1 |
| `no_open_matching_restaurants` | 1 |

## 2. Five Multi-Turn Safety Scripts (Real DB + `/mcp` + `FakeLLMAdapter`)

| Script | Result | Tool Calls | Latency (ms) |
|---|---|---:|---:|
| 1. make it two | **PASS** | 2 | 10702 |
| 2. less spicy swap | **PASS** | 4 | 15156 |
| 3. yes after preview | **PASS** | 3 | 11031 |
| 4. edit after preview | **PASS** | 4 | 14875 |
| 5. high-value 2nd approval | **PASS** | 4 | 14250 |

**Multi-turn script pass rate:** `5/5`

## 3. Live Gemini Intent Evals

| Metric | Value |
|---|---|
| Intents evaluated | 40 |
| Task success rate | 40/40 (100.0%) |
| Constraint violations | 0/40 (0.0%) |
| Avg tool calls / intent | 2.08 |
| Latency p50 (ms) | 16671 |
| Latency p95 (ms) | 33422 |
| Total tokens (in / out) | 16246 / 52383 |
| Est. cost (USD, list price) | $0.0226 |
