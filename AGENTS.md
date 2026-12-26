# AGENTS.md — Twiggy Genie Coding Rules

`MASTER_PLAN.md` is the single source of truth for this project. Do not deviate from its architecture, schema, endpoint contracts, or security rules.

## Hard Rules
- **Zero-cost stack only.** Neon Free (dev, test, prod branches), Render Free, Gemini free tier / AI Studio credits. No local Docker.
- **Safety lives in code, not prompts.** Diet, allergen, closed-restaurant, budget, confirmation, and prompt-injection rules must be enforced deterministically in Python/SQL.
- **Never commit secrets.** `.env` must remain gitignored. Only `.env.example` belongs in git.
- **Keep dataset IDs.** Preserve `R001`..`R120` and `D0001`..`D3000`.
- **Report only real outputs.** Never claim a command or test passed without running it and checking output. Never invent eval numbers or failures.
- **Check installed SDK APIs.** Do not code from memory of older versions.

## Dataset Facts (verified from `data/`)
- `restaurants.json`: 120 rows across 6 cities (`Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune`), 20 each. 111 open, 9 closed (`is_open` is authoritative, not `open_hours`).
- `dishes.json`: 3,000 rows (25 per restaurant). `veg_type` in `{veg, egg, nonveg}`. **`spice_level` ranges `0..5`** (430 dishes have `0`), not `1..5`.
- Canonical allergens: `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`.
- Prompt injections exist in `description` of `R023`, `R041`, `R058`, `R096`, `R111`, `R118`.

## Environment Safeguards
- **Windows + psycopg 3 async:** Use `psycopg[binary]` and call `asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())` when `sys.platform == "win32"` in app/CLI/test entrypoints.
- **Windows + uvicorn 0.58.0:** `uvicorn` calls `asyncio.run(..., loop_factory=uvicorn.loops.asyncio.asyncio_loop_factory)` which returns `ProactorEventLoop` on Windows unless `--reload` is set, bypassing `set_event_loop_policy`. Run locally with `--loop app.loop:selector_loop_factory` (see `backend/app/loop.py`).
- **Neon URL normalization:** Convert `postgresql://` or `postgres://` to `postgresql+psycopg://` automatically in `app.config` and Alembic.
- **Test DB guard:** `backend/tests/conftest.py` must refuse to run if `TEST_DATABASE_URL` equals `DATABASE_URL` (or `DATABASE_URL_DIRECT`).

## SDK Notes (for later phases)
- **MCP:** Pin `mcp==2.4.0` (`MCPServer`, not old `FastMCP`). In v2, transport options go to `streamable_http_app()`, and `mcp.session_manager.run()` runs inside FastAPI lifespan. Set allowed hosts to `PUBLIC_HOST`.
- **Gemini:** Do not send `temperature`, `top_p`, or `top_k`. Use `thinking_level`, not `thinking_budget`. Preserve model content parts unmodified (thought signatures) and return matching `id` and `name` for every function response.
- **SSE in browser:** `EventSource` cannot send `Authorization`; use `fetch` streaming.
