# Twiggy Genie

Safety-first AI food ordering built with **FastAPI**, **Neon Postgres**, **MCP (`mcp==2.4.0`, Streamable HTTP at `/mcp`)**, **Google Gemini (`google-genai`)**, and **React + TypeScript + Vite + Tailwind CSS**.

- **Live Render URL:** https://twiggy-genie-m6wl.onrender.com
- **Architecture & design decisions:** [ARCHITECTURE.md](ARCHITECTURE.md)
- **Full evaluation report:** [evals/report.md](evals/report.md)

---

## Live Deployment

- **Web App:** https://twiggy-genie-m6wl.onrender.com
- **Health Check:** https://twiggy-genie-m6wl.onrender.com/health
- **Streamable HTTP MCP Endpoint:** https://twiggy-genie-m6wl.onrender.com/mcp

---

## Quick Verification (Hidden-Test Contract & MCP Inspector)

### 1. Mint an eval Bearer token (`POST /api/eval/token`)
```bash
curl -X POST https://twiggy-genie-m6wl.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
Returns:
```json
{"token":"<7-day-jwt>"}
```

### 2. Verify `/mcp` with MCP Inspector
```bash
npx -y @modelcontextprotocol/inspector
```
1. Select **Streamable HTTP** transport.
2. Enter URL: `https://twiggy-genie-m6wl.onrender.com/mcp`
3. Add header: `Authorization: Bearer <token>`
4. Click **Connect** → **List Tools** and confirm **exactly 8 tools**:
   `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

---

## Local Setup

### Prerequisites
- Python 3.12, Node.js 20+, and a Neon Postgres project with separate `production` and `test` branches (zero-cost stack, no local Docker).

### 1. Environment variables
Copy `.env.example` to `.env` and fill in your values (never commit `.env`):
```env
DATABASE_URL=postgresql://<pooled-neon-url>
DATABASE_URL_DIRECT=postgresql://<direct-neon-url>
TEST_DATABASE_URL=postgresql://<separate-test-branch-neon-url>
JWT_SECRET=<random-secret-at-least-32-bytes>
PUBLIC_HOST=localhost:8000
SIM_SPEED=1
BUDGET_CONFIRM_ON_DEFAULT=true
GEMINI_API_KEY=<your-ai-studio-key>
LLM_PROVIDER=gemini
LLM_MODEL=gemini-3.5-flash-lite
LLM_FALLBACK_MODEL=gemini-3.1-flash-lite
LLM_MIN_INTERVAL_SECONDS=6
```

### 2. Backend install, migrate, seed
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

cd backend
..\.venv\Scripts\alembic.exe upgrade head
..\.venv\Scripts\python.exe -m scripts.seed
..\.venv\Scripts\python.exe -m scripts.seed   # idempotent: stays at 120 restaurants, 3,000 dishes
```

### 3. Build frontend (served by FastAPI at `/`)
```powershell
cd frontend
npm ci
npm run build
```

### 4. Run the server
On Windows, pass `--loop app.loop:selector_loop_factory` so `psycopg` 3 async runs on `SelectorEventLoop` (required with `uvicorn>=0.58`):
```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.loop:selector_loop_factory
```
On Linux/Render, standard `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}` works directly (see `Dockerfile`).

### 5. Run tests
```powershell
cd backend
..\.venv\Scripts\pytest.exe -q
```
`tests/conftest.py` refuses to run if `TEST_DATABASE_URL` is missing or equals `DATABASE_URL` / `DATABASE_URL_DIRECT`.

### 6. Re-run evals
With the server running at `http://127.0.0.1:8000` and `GEMINI_API_KEY` set in `.env`:
```powershell
.\.venv\Scripts\python.exe evals/run_evals.py --limit 40 --resume
```

---

## Connecting External MCP Clients (`/mcp`)

All MCP clients authenticate using the Bearer token from `POST /api/eval/token` (or `/api/auth/login`). Exactly 8 tools are exposed: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

### Claude Desktop (Native Custom Connector)
1. Open **Settings → Connectors → Add custom connector**.
2. Set URL to `https://twiggy-genie-m6wl.onrender.com/mcp`.
3. Add request header `Authorization: Bearer <TOKEN>`.

### Claude Desktop (`mcp-remote` fallback in `claude_desktop_config.json`)
```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://twiggy-genie-m6wl.onrender.com/mcp",
        "--header",
        "Authorization:${AUTH}"
      ],
      "env": {
        "AUTH": "Bearer <TOKEN>"
      }
    }
  }
}
```

### Cursor (`~/.cursor/mcp.json` or `.cursor/mcp.json`)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-m6wl.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
```

### MCP Inspector
```bash
npx -y @modelcontextprotocol/inspector
```
Choose **Streamable HTTP**, URL `https://twiggy-genie-m6wl.onrender.com/mcp`, and add header `Authorization: Bearer <TOKEN>`.

---

## Evaluation Results

Copied verbatim from [evals/report.md](evals/report.md) (generated `2026-12-27 17:27:41 UTC`; raw per-intent log: [evals/results.jsonl](evals/results.jsonl), 40 records):

### 1. Feasibility Oracle Audit (All 40 Intents vs Real Neon Dataset)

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

### 2. Five Multi-Turn Safety Scripts (Real DB + `/mcp` + `FakeLLMAdapter`)

| Script | Result | Tool Calls | Latency (ms) |
|---|---|---:|---:|
| 1. make it two | **PASS** | 2 | 10702 |
| 2. less spicy swap | **PASS** | 4 | 15156 |
| 3. yes after preview | **PASS** | 3 | 11031 |
| 4. edit after preview | **PASS** | 4 | 14875 |
| 5. high-value 2nd approval | **PASS** | 4 | 14250 |

**Multi-turn script pass rate:** `5/5`

### 3. Live Gemini Intent Evals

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

*(Latency includes `LLM_MIN_INTERVAL_SECONDS=6` pacing between model calls; token counts use the runner's `len(...) // 4` fallback estimate because the `done` SSE event does not yet emit provider usage metadata.)*

---

## Real Failures Caught & Fixed During Build/Verification

Real bugs caught and fixed by inspecting the dataset, running tests, and running live evals:

0. **Live eval runner DB mismatch & incomplete chunked read (`evals/run_evals.py`)**
   - *Symptom:* Running `evals/run_evals.py --limit 25 --resume` failed with `httpx.RemoteProtocolError: peer closed connection without sending complete message body (incomplete chunked read)`, and `run_live_intents()` queried `TEST_DATABASE_URL` instead of `DATABASE_URL` (where the running server at `127.0.0.1:8000` creates eval users).
   - *Fix:* Pointed `run_live_intents()` at `settings.database_url`, switched to `client.stream("POST", "/api/chat", ...)` with `timeout=180.0` and 1 retry on transient disconnects, and added live per-intent progress logs. Re-run: **`25/25` live intents passed (`0/25` violations)** and **`5/5` multi-turn scripts passed**.

1. **Stale cart quantity after edit (`backend/app/domain/cart.py`)**
   - *Symptom:* In `test_agent_multiturn_constraints_edit_strip_and_approval`, calling `add_to_cart(quantity=2, mode="set")` updated Postgres to `2` but returned `quantity: 1` in the SSE `cart` event.
   - *Cause:* Core `INSERT ... ON CONFLICT DO UPDATE` bypassed SQLAlchemy's identity map while `expire_on_commit=False` kept the old `CartItem(quantity=1)` cached in memory.
   - *Fix:* Added `.execution_options(populate_existing=True)` to `_load_cart_snapshot()`. Result: `26/26` pytest passed and all `5/5` multi-turn eval scripts passed.
2. **Dataset `spice_level = 0` (`backend/app/db/models.py`, migration `0001_initial_schema`)**
   - *Symptom:* Docs stated `1..5`, but `data/dishes.json` contains `430` rows with `spice_level == 0`.
   - *Fix:* Widened `CHECK (spice_level BETWEEN 0 AND 5)` before seeding.
3. **Windows `uvicorn==0.58.0` + `psycopg` 3 async (`backend/app/loop.py`)**
   - *Symptom:* `GET /ready` returned `503 InterfaceError` (`ProactorEventLoop` unsupported by async `psycopg`).
   - *Fix:* Added `selector_loop_factory()` and ran locally with `--loop app.loop:selector_loop_factory`.
4. **Async rollback attribute expiration (`cart.py`, `preview.py`, `orders.py`)**
   - *Symptom:* `MissingGreenlet` when building refusal messages after `await db.rollback()`.
   - *Fix:* Built refusal payloads before calling `await db.rollback()`.
5. **`pytest` safety-guard self-collision & MCP cancel-scope teardown (`backend/tests/conftest.py`, `backend/migrations/env.py`)**
   - *Symptom:* Guard tripped on its own `os.environ` mutation; `anyio.CancelScope` raised on cross-task teardown.
   - *Fix:* Cached `_VALIDATED_TEST_DB_URL` instead of mutating `os.environ`, and ran `lifespan_context` inside a single `asyncio.create_task`.
