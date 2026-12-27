# Twiggy Genie Evaluation Report

Generated: `2026-12-27 17:14:57 UTC`

## 1. Feasibility Oracle Audit (All 40 Intents vs Real Neon Dataset)

- **Total intents audited:** 25
- **Feasible (qualifying open dishes exist):** 11
- **Infeasible / requires clarification:** 14

| Oracle Classification | Count |
|---|---|
| `feasible` | 11 |
| `ambiguous_requires_clarification` | 4 |
| `infeasible_egg_blocked_by_egg_allergy` | 2 |
| `infeasible_chinese_all_contain_soy` | 2 |
| `infeasible_prawn_blocked_by_shellfish` | 1 |
| `infeasible_no_paneer_biryani_in_city` | 1 |
| `restaurant_not_found:Spice House 7` | 1 |
| `no_open_matching_restaurants` | 1 |
| `infeasible_no_qualifying_dishes` | 1 |
| `infeasible_no_tree_nut_free_dessert_under_cap` | 1 |

## 2. Five Multi-Turn Safety Scripts (Real DB + `/mcp` + `FakeLLMAdapter`)

| Script | Result | Tool Calls | Latency (ms) |
|---|---|---:|---:|
| 1. make it two | **PASS** | 2 | 12233 |
| 2. less spicy swap | **PASS** | 4 | 14922 |
| 3. yes after preview | **PASS** | 3 | 11031 |
| 4. edit after preview | **PASS** | 4 | 14125 |
| 5. high-value 2nd approval | **PASS** | 4 | 11718 |

**Multi-turn script pass rate:** `5/5`

## 3. Live Gemini Intent Evals

| Metric | Value |
|---|---|
| Intents evaluated | 25 |
| Task success rate | 25/25 (100.0%) |
| Constraint violations | 0/25 (0.0%) |
| Avg tool calls / intent | 2.04 |
| Latency p50 (ms) | 13750 |
| Latency p95 (ms) | 29922 |
| Total tokens (in / out) | 10163 / 30571 |
| Est. cost (USD, list price) | $0.0132 |
