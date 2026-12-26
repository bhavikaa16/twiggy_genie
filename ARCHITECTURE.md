# Twiggy Genie — Architecture

Twiggy Genie is a safety-first, single-service AI food ordering app combining a React + TypeScript web UI, a custom tool-calling Genie agent, a Streamable HTTP MCP server (`/mcp`) with exactly 8 tools, deterministic code-level guardrails, and Neon Postgres.

## System Architecture

```mermaid
flowchart TB
  UI["React + Vite + Tailwind Web App\n(Chat, Cart, ConfirmCard, Tracker, TraceDrawer, Voice)"] -->|"REST + fetch SSE\n(Authorization: Bearer JWT)"| API
  EXT["External MCP Clients\n(Claude Desktop, Cursor, Inspector, Hidden Tests)"] -->|"Streamable HTTP /mcp\n(Authorization: Bearer JWT)"| MCP
  subgraph SVC["Single FastAPI Service (Render Free Docker)"]
    API["REST API\n(/api/auth, /eval/token, /profile, /restaurants, /cart, /orders, /chat, /context)"]
    AG["Genie Agent Loop\n(7 MCP tools + ask_clarification; never place_order)"]
    APP["approval.py\n(only caller of place_order)"]
    MCP["MCP Server (/mcp, mcp==2.4.0)\nExact 8 tools + Bearer middleware"]
    DOM["Domain Services\n(search, cart, preview, orders, eta, simulator, preferences)"]
    GR["Deterministic Guardrails\n(diet, allergens, budget, injection, normalize)"]
    SPA["Static SPA Handler\n(frontend/dist, never intercepts /api or /mcp)"]
    API --> AG
    API --> APP
    API --> DOM
    AG -->|"Streamable HTTP + user Bearer JWT"| MCP
    APP -->|"Streamable HTTP + user Bearer JWT"| MCP
    MCP --> DOM
    DOM --> GR
  end
  AG --> LLM["Gemini Adapter (google-genai)\nPacing, retry/backoff, fallback, FakeLLMAdapter"]
  DOM --> DB[("Neon Postgres\n(dev/prod + separate test branch)")]
```

## Key Design Decisions

### 1. Server-side `confirmation_id` + Postgres `FOR UPDATE` two-step commit
- Calling `preview_order` generates a 32-byte `secrets.token_urlsafe(32)` token with a 5-minute TTL, stores **only** its SHA-256 `id_hash` in `confirmations`, computes a canonical SHA-256 `cart_hash` (`restaurant_id`, sorted `(dish_id, quantity, unit_price)`, `total`, `delivery_address`, `lat`, `lng`), and invalidates any older unused previews.
- `place_order` runs inside **one PostgreSQL transaction**: locks the user's `carts` row (`FOR UPDATE`), locks the `confirmations` row (`FOR UPDATE`), verifies ownership, unused (`used_at IS NULL`), not invalidated, unexpired, exact `cart_hash` match, `is_open`, diet/allergens, and `confirm_high_value` (orders `> ₹2,000` or `> default_budget` when `BUDGET_CONFIRM_ON_DEFAULT=true`). On `HIGH_VALUE_NOT_CONFIRMED`, the confirmation ticket stays usable for retry. On success, it inserts `orders` + `order_items`, sets `used_at`, clears the cart, and clears session pending confirmation state atomically.

### 2. Genie's turn-break consent model (and honest MCP limitation)
- Inside Genie's agent loop (`backend/app/agent/loop.py`), the LLM receives **only 7 MCP tools** (never `place_order`) plus a local `ask_clarification(question)` tool.
- When `preview_order` succeeds, `confirmation_id` is **stripped** before returning the tool result to the LLM and saved strictly on `chat_sessions.pending_confirmation_id`.
- Only `backend/app/agent/approval.py` may invoke `place_order`, triggered either by the UI **Confirm** button (`POST /api/chat/confirm`) or a strict whole-message approval phrase (`"yes"`, `"confirm"`, `"haan"`, `"order kar do"`) on a **later** turn. Compound messages like `"yes but make it two"` are rejected as approvals and routed as cart edits, which immediately clear the pending confirmation.
- **Honest limitation for external MCP clients:** External clients (Claude Desktop, Cursor, eval harnesses) calling `/mcp` directly have access to all 8 contract tools including `place_order`, because the MCP specification requires exposing all 8 tools. External clients are still fully protected by cryptographic `confirmation_id`, `cart_hash`, 5-minute TTL, single-use DB constraints, `is_open`, diet/allergen re-checks, and `confirm_high_value=true`, though turn-break consent UI lives in the connecting client rather than our chat loop.

### 3. Ask-vs-act policy
- Genie calls `ask_clarification(question)` and ends the turn immediately **only** when acting would be a guess (no food/cuisine/mood signal such as `"something nice"`, or ambiguous edit target such as `"make it two"` with an empty cart).
- Otherwise Genie acts directly via MCP tools and states assumptions clearly. When no dish satisfies all constraints, it states which constraint blocks and offers one safe alternative without relaxing any rule silently.

### 4. Deterministic code-level guardrails
- **Diet (`diet.py`):** `veg` → `{veg}`, `jain` → `{veg}` + `jain_friendly=true`, `eggetarian` → `{veg, egg}`, `nonveg` → `{veg, egg, nonveg}`. Request flags (`veg_only`, `jain_only`) can only tighten.
- **Allergens (`allergens.py`, `normalize.py`):** Normalizes aliases (`peanuts`, `milk`, `wheat`, `prawn`, `nuts` → `peanut` + `tree_nut`); unknown allergens raise HTTP `422`. Blocks any overlap **and** explicitly blocks `veg_type == 'egg'` when the user has an `egg` allergy.
- **Session constraint injection (`constraints.py`):** Extracts allergens, budget, ETA, diet, and spice keywords (`"spicy"` → `min_spice >= 3`) from chat messages and injects them into every tool call (tighten-only).
- **Closed restaurants:** `is_open` (not `open_hours`) is authoritative and rejected at `add_to_cart`, `preview_order`, and `place_order`.
- **Per-user isolation:** Identity is derived exclusively from the Bearer JWT (`deps.py` for REST, `MCPBearerAuthMiddleware` + `ContextVar` for `/mcp`). Accessing another user's order returns HTTP `404`.

### 5. Prompt-injection defense (3 layers)
1. **No address-change tool & no unconfirmed ordering:** Even a compromised model cannot change delivery addresses or place orders directly.
2. **Sentence-level sanitization & logging (`injection.py`):** Drops instruction-like sentences (verified across `R023`, `R041`, `R058`, `R096`, `R111`, `R118`) and logs detections to `security_events`.
3. **Delimiter escaping & wrapping:** Escapes `<` and `>` before wrapping descriptions inside `<untrusted_restaurant_data>...</untrusted_restaurant_data>`.

### 6. Single-URL Deployment & Routing
- A multi-stage `Dockerfile` builds `frontend/dist` with Node 20 and copies it into a `python:3.12-slim` image.
- `backend/app/main.py` registers all `/api/*`, `/health`, and `/ready` routes first, then mounts `_make_mcp_and_spa_app(protected_mcp_app)` at `"/"` so `/mcp` handles `GET`/`POST`/`DELETE`/`OPTIONS` with **no HTTP 307 redirect**, non-reserved `GET`/`HEAD` requests serve the built SPA, and unknown `/api/*` paths return `404`.
