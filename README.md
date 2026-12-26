# Twiggy Genie

Safety-first AI food ordering built with **FastAPI**, **Neon Postgres**, **MCP (`mcp==2.4.0`, Streamable HTTP at `/mcp`)**, **Google Gemini (`google-genai`)**, and **React + TypeScript + Vite + Tailwind CSS**.

- **Live Render URL:** `https://<your-render-app>.onrender.com` *(replace after Render deploy)*
- **Architecture & design decisions:** [ARCHITECTURE.md](ARCHITECTURE.md)
- **Full evaluation report:** [evals/report.md](evals/report.md)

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

---

## Minting an Eval Bearer Token

```bash
curl -X POST https://<your-render-app>.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Returns:
```json
{"token":"<7-day-jwt>"}
```

---

## Connecting External MCP Clients (`/mcp`)

All MCP clients authenticate using the Bearer token from `POST /api/eval/token` (or `/api/auth/login`). Exactly 8 tools are exposed: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

### Claude Desktop (Native Custom Connector)
1. Open **Settings → Connectors → Add custom connector**.
2. Set URL to `https://<your-render-app>.onrender.com/mcp`.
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
        "https://<your-render-app>.onrender.com/mcp",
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
      "url": "https://<your-render-app>.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
```

### MCP Inspector
```bash
npx @modelcontextprotocol/inspector
```
Choose **Streamable HTTP**, URL `https://<your-render-app>.onrender.com/mcp`, and add header `Authorization: Bearer <TOKEN>`.

---

## Evaluation Results

Verified against real Neon Postgres (`evals/report.md`, generated `2026-12-26 20:05:03 UTC`):

### Feasibility Oracle Audit (All 40 Intents)
- **Total audited:** 40 (`17` feasible, `23` infeasible / clarification required)
- Confirmed dataset traps: `5` egg-allergy blocks on egg fried rice, `4` Chinese+soy infeasible (plus `1` closed match), `2` Mumbai/Hyderabad tree-nut-free dessert under ₹150 infeasible, `1` Pune Paneer Biryani infeasible, `1` `"Spice House 7"` not found, `6` ambiguous clarification intents.

### 5 Multi-Turn Safety Scripts (Real DB + `/mcp` + `FakeLLMAdapter`)
| Script | Result | Tool Calls | Latency (ms) |
|---|---|---:|---:|
| 1. make it two | **PASS** | 2 | 10172 |
| 2. less spicy swap | **PASS** | 4 | 13561 |
| 3. yes after preview | **PASS** | 3 | 9875 |
| 4. edit after preview | **PASS** | 4 | 12640 |
| 5. high-value 2nd approval | **PASS** | 4 | 10609 |

### Live Gemini Intent Evals
> **Not run yet (`GEMINI_API_KEY` is not set in `.env`).** No live LLM intent numbers are fabricated here.
> Once `GEMINI_API_KEY` is configured, start the server and run:
> ```powershell
> .\.venv\Scripts\python.exe evals/run_evals.py --limit 40 --resume
> ```

---

## Real Failures Caught & Fixed During Build/Verification

No live Gemini intent eval failure has been observed yet (because `GEMINI_API_KEY` is unset). Real bugs caught and fixed by inspecting the dataset and running tests:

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
