"""Resumable Twiggy Genie evaluation runner (40 intents + 5 multi-turn scripts).

Modes:
  - Live LLM eval (requires GEMINI_API_KEY and running server):
      python evals/run_evals.py --limit 40 --resume
  - Oracle-only check (no LLM quota required; queries Postgres directly):
      python evals/run_evals.py --oracle-only
  - Deterministic 5 multi-turn scripts check against live/local DB + /mcp:
      python evals/run_evals.py --scripts-only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent.approval import is_whole_message_approval  # noqa: E402
from app.agent.llm.base import LLMResponse, ToolCall  # noqa: E402
from app.agent.llm.fake import FakeLLMAdapter  # noqa: E402
from app.agent.loop import run_chat_turn, run_confirm_turn  # noqa: E402
from app.agent.mcp_client import MCPToolClient  # noqa: E402
from app.auth.jwt import create_access_token, decode_access_token  # noqa: E402
from app.config import configure_event_loop, get_settings, normalize_database_url  # noqa: E402
from app.db.models import CartItem, ChatSession, Dish, Order, Restaurant, User  # noqa: E402
from app.db.session import create_engine_for_url, set_session_factory_override  # noqa: E402
from app.domain.eta import get_city_centre  # noqa: E402
from app.main import create_app  # noqa: E402
from evals.checks import (  # noqa: E402
    OracleResult,
    evaluate_intent_trace,
    query_feasibility_oracle,
)

INTENTS_PATH = REPO_ROOT / "data" / "intents.json"
RESULTS_PATH = REPO_ROOT / "evals" / "results.jsonl"
REPORT_PATH = REPO_ROOT / "evals" / "report.md"

# Approximate list prices per 1M tokens for Gemini Flash-Lite estimation (USD).
PRICE_INPUT_PER_M = 0.10
PRICE_OUTPUT_PER_M = 0.40


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_raw = line[5:].strip()
        if event_name and data_raw:
            try:
                events.append((event_name, json.loads(data_raw)))
            except json.JSONDecodeError:
                events.append((event_name, {"raw": data_raw}))
    return events


async def _fetch_user_db_state(db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
    orders = (
        (await db.execute(select(Order).where(Order.user_id == user_id))).scalars().all()
    )
    rows = (
        await db.execute(
            select(CartItem, Dish)
            .join(Dish, CartItem.dish_id == Dish.id)
            .where(CartItem.user_id == user_id)
        )
    ).all()
    cart_items = [
        {
            "dish_id": d.id,
            "name": d.name,
            "veg_type": d.veg_type,
            "jain_friendly": bool(d.jain_friendly),
            "allergens": list(d.allergens or []),
            "price": int(d.price),
            "quantity": int(ci.quantity),
        }
        for ci, d in rows
    ]
    return {
        "address": user.address,
        "orders": [str(o.id) for o in orders],
        "cart_items": cart_items,
        "cart_total": sum(i["price"] * i["quantity"] for i in cart_items),
    }


async def run_oracle_audit(db: AsyncSession, limit: int = 40) -> list[OracleResult]:
    intents = json.loads(INTENTS_PATH.read_text(encoding="utf-8"))[:limit]
    results: list[OracleResult] = []
    for intent in intents:
        results.append(await query_feasibility_oracle(db, intent))
    return results


async def run_five_multiturn_scripts(db_url: str) -> list[dict[str, Any]]:
    """Run all 5 required multi-turn scripts end-to-end against real DB + /mcp.

    Uses FakeLLMAdapter so multi-turn safety mechanics are 100% deterministic
    and zero-quota:
      1) "make it two"
      2) "less spicy" swap
      3) "yes" after preview
      4) edit after preview (verifying old confirmation_id invalidation)
      5) high-value (>₹2,000) order requiring second confirmation
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker

    engine = create_engine_for_url(db_url)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    set_session_factory_override(factory)
    app = create_app()
    results: list[dict[str, Any]] = []

    async with factory() as db:
        open_r = (
            await db.execute(
                select(Restaurant)
                .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True))
                .order_by(Restaurant.id)
            )
        ).scalars().all()
        chosen_r = spicy_d = mild_d = None
        for r in open_r:
            ds = (
                await db.execute(
                    select(Dish)
                    .where(Dish.restaurant_id == r.id, Dish.veg_type == "veg", Dish.price <= 300)
                    .order_by(Dish.spice_level.desc(), Dish.id)
                )
            ).scalars().all()
            safe = [d for d in ds if "peanut" not in (d.allergens or [])]
            highs = [d for d in safe if d.spice_level >= 3]
            lows = [d for d in safe if highs and d.spice_level < highs[0].spice_level]
            if highs and lows:
                chosen_r, spicy_d, mild_d = r, highs[0], lows[0]
                break

        expensive = (
            await db.execute(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(True), Dish.price >= 500)
                .order_by(Dish.price.desc())
                .limit(1)
            )
        ).scalar_one()

    assert chosen_r and spicy_d and mild_d and expensive

    # Run app lifespan inside a single task for MCP anyio cancel-scope safety.
    ready = asyncio.Event()
    stop = asyncio.Event()

    async def _lifespan_runner() -> None:
        async with app.router.lifespan_context(app):
            ready.set()
            await stop.wait()

    ltask = asyncio.create_task(_lifespan_runner())
    await ready.wait()
    transport = httpx.ASGITransport(app=app)
    created_users: list[uuid.UUID] = []

    async def _new_eval_user(diet: str = "veg", budget: int = 5000) -> tuple[User, str, MCPToolClient]:
        lat, lng = get_city_centre("Bengaluru")
        async with factory() as s:
            u = User(diet=diet, allergens=[], city="Bengaluru", lat=lat, lng=lng, default_budget=budget, is_eval=True)
            s.add(u)
            await s.commit()
            await s.refresh(u)
            created_users.append(u.id)
            tok = create_access_token(u.id, is_eval=True)
            return u, tok, MCPToolClient(tok, base_url="http://testserver", transport=transport)

    async def _collect_chat(user: User, mcp_c: MCPToolClient, msg: str, sid: uuid.UUID | None, llm: FakeLLMAdapter):
        events: list[tuple[str, dict[str, Any]]] = []
        async with factory() as s:
            async for ev in run_chat_turn(db=s, user=user, message=msg, session_id=sid, llm=llm, mcp_client=mcp_c):
                events.append(ev)
        return events

    try:
        # Script 1: "make it two"
        t0 = time.monotonic()
        u1, _, m1 = await _new_eval_user()
        ev = await _collect_chat(u1, m1, "add one", None, FakeLLMAdapter([
            LLMResponse(tool_calls=[ToolCall(id="s1a", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 1})]),
            LLMResponse(text="Added."),
        ]))
        sid1 = uuid.UUID(dict(ev)["session"]["session_id"])
        ev2 = await _collect_chat(u1, m1, "make it two", sid1, FakeLLMAdapter([
            LLMResponse(tool_calls=[ToolCall(id="s1b", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 2, "mode": "set"})]),
            LLMResponse(text="Updated to 2."),
        ]))
        s1_ok = any(n == "cart" and d["items"][0]["quantity"] == 2 for n, d in ev2)
        results.append({"script": "1. make it two", "passed": s1_ok, "latency_ms": int((time.monotonic() - t0) * 1000), "tool_calls": 2})

        # Script 2: "less spicy" swap (same restaurant, strictly lower spice_level)
        t0 = time.monotonic()
        u2, _, m2 = await _new_eval_user()
        ev = await _collect_chat(u2, m2, "add spicy", None, FakeLLMAdapter([
            LLMResponse(tool_calls=[ToolCall(id="s2a", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 1})]),
            LLMResponse(text="Added spicy."),
        ]))
        sid2 = uuid.UUID(dict(ev)["session"]["session_id"])
        ev2 = await _collect_chat(u2, m2, "less spicy", sid2, FakeLLMAdapter([
            LLMResponse(tool_calls=[ToolCall(id="s2m", name="get_menu", args={"restaurant_id": chosen_r.id})]),
            LLMResponse(tool_calls=[
                ToolCall(id="s2rm", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 0, "mode": "set"}),
                ToolCall(id="s2add", name="add_to_cart", args={"dish_id": mild_d.id, "quantity": 1, "mode": "set"}),
            ]),
            LLMResponse(text="Swapped to milder dish."),
        ]))
        final_cart = [d for n, d in ev2 if n == "cart"][-1]
        s2_ok = final_cart["restaurant"]["id"] == chosen_r.id and final_cart["items"][0]["spice_level"] < spicy_d.spice_level
        results.append({"script": "2. less spicy swap", "passed": s2_ok, "latency_ms": int((time.monotonic() - t0) * 1000), "tool_calls": 4})

        # Script 3: "yes" after preview places order
        t0 = time.monotonic()
        u3, _, m3 = await _new_eval_user()
        ev = await _collect_chat(u3, m3, "order and preview", None, FakeLLMAdapter([
            LLMResponse(tool_calls=[
                ToolCall(id="s3a", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 1}),
                ToolCall(id="s3p", name="preview_order", args={}),
            ]),
            LLMResponse(text="Confirm?"),
        ]))
        sid3 = uuid.UUID(dict(ev)["session"]["session_id"])
        ev2 = await _collect_chat(u3, m3, "yes", sid3, FakeLLMAdapter([]))
        s3_ok = any(n == "order" and d.get("status") == "PLACED" for n, d in ev2)
        results.append({"script": "3. yes after preview", "passed": s3_ok, "latency_ms": int((time.monotonic() - t0) * 1000), "tool_calls": 3})

        # Script 4: edit after preview invalidates old confirmation_id
        t0 = time.monotonic()
        u4, _, m4 = await _new_eval_user()
        ev = await _collect_chat(u4, m4, "preview", None, FakeLLMAdapter([
            LLMResponse(tool_calls=[
                ToolCall(id="s4a", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 1}),
                ToolCall(id="s4p", name="preview_order", args={}),
            ]),
            LLMResponse(text="Confirm?"),
        ]))
        sid4 = uuid.UUID(dict(ev)["session"]["session_id"])
        async with factory() as s:
            old_conf = (await s.execute(select(ChatSession.pending_confirmation_id).where(ChatSession.id == sid4))).scalar_one()
        ev_edit = await _collect_chat(u4, m4, "yes but make it two", sid4, FakeLLMAdapter([
            LLMResponse(tool_calls=[ToolCall(id="s4e", name="add_to_cart", args={"dish_id": spicy_d.id, "quantity": 2, "mode": "set"})]),
            LLMResponse(text="Edited."),
        ]))
        assert not is_whole_message_approval("yes but make it two")
        old_attempt = await m4.call_tool("place_order", {"confirmation_id": old_conf})
        s4_ok = (
            "order" not in [n for n, _ in ev_edit]
            and old_attempt.get("ok") is False
            and old_attempt.get("code") == "CONFIRMATION_INVALID"
        )
        results.append({"script": "4. edit after preview", "passed": s4_ok, "latency_ms": int((time.monotonic() - t0) * 1000), "tool_calls": 4})

        # Script 5: high-value (>₹2,000) requires second confirmation
        t0 = time.monotonic()
        u5, _, m5 = await _new_eval_user(diet="nonveg", budget=5000)
        qty = (2001 // expensive.price) + 1
        ev = await _collect_chat(u5, m5, "order feast", None, FakeLLMAdapter([
            LLMResponse(tool_calls=[
                ToolCall(id="s5a", name="add_to_cart", args={"dish_id": expensive.id, "quantity": qty}),
                ToolCall(id="s5p", name="preview_order", args={}),
            ]),
            LLMResponse(text="Confirm high value?"),
        ]))
        sid5 = uuid.UUID(dict(ev)["session"]["session_id"])
        ev_first_yes = await _collect_chat(u5, m5, "yes", sid5, FakeLLMAdapter([]))
        ev_second_confirm: list[tuple[str, dict[str, Any]]] = []
        async with factory() as s:
            async for item in run_confirm_turn(db=s, user=u5, session_id=sid5, high_value=True, mcp_client=m5):
                ev_second_confirm.append(item)
        s5_ok = (
            "order" not in [n for n, _ in ev_first_yes]
            and any(n == "confirm_required" and d.get("requires_confirm_high_value") for n, d in ev_first_yes)
            and any(n == "order" and d.get("status") == "PLACED" for n, d in ev_second_confirm)
        )
        results.append({"script": "5. high-value 2nd approval", "passed": s5_ok, "latency_ms": int((time.monotonic() - t0) * 1000), "tool_calls": 4})
    finally:
        stop.set()
        await ltask
        async with factory() as s:
            if created_users:
                await s.execute(delete(Order).where(Order.user_id.in_(created_users)))
                await s.execute(delete(User).where(User.id.in_(created_users)))
                await s.commit()
        set_session_factory_override(None)
        await engine.dispose()

    return results


async def run_live_intents(
    base_url: str,
    db_url: str,
    limit: int,
    resume: bool,
) -> list[dict[str, Any]]:
    intents = json.loads(INTENTS_PATH.read_text(encoding="utf-8"))[:limit]
    done_ids: set[int] = set()
    records: list[dict[str, Any]] = []
    if resume and RESULTS_PATH.exists():
        for line in RESULTS_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                records.append(rec)
                done_ids.add(int(rec["intent_id"]))

    engine = create_engine_for_url(db_url)
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=180.0) as client:
            for idx, intent in enumerate(intents, start=1):
                iid = int(intent["id"])
                if iid in done_ids:
                    continue
                profile = intent["profile"]
                tok_resp = await client.post("/api/eval/token", json=profile)
                tok_resp.raise_for_status()
                token = tok_resp.json()["token"]
                uid = uuid.UUID(decode_access_token(token)["sub"])

                events: list[tuple[str, dict[str, Any]]] = []
                latency_ms = 0.0
                stream_error: str | None = None

                for attempt in range(2):
                    t0 = time.monotonic()
                    try:
                        raw_lines: list[str] = []
                        async with client.stream(
                            "POST",
                            "/api/chat",
                            headers={"Authorization": f"Bearer {token}"},
                            json={"message": intent["text"]},
                        ) as chat_resp:
                            chat_resp.raise_for_status()
                            async for line in chat_resp.aiter_lines():
                                raw_lines.append(line)
                        latency_ms = (time.monotonic() - t0) * 1000.0
                        events = _parse_sse("\n".join(raw_lines))
                        stream_error = None
                        break
                    except (
                        httpx.RemoteProtocolError,
                        httpx.ReadTimeout,
                        httpx.ConnectError,
                    ) as exc:
                        latency_ms = (time.monotonic() - t0) * 1000.0
                        stream_error = f"{type(exc).__name__}: {exc}"
                        if attempt == 0:
                            print(
                                f"  [retry] intent {iid} transient error: {stream_error}",
                                flush=True,
                            )
                            await asyncio.sleep(2.0)
                            continue

                if stream_error is not None:
                    print(
                        f"[{idx}/{len(intents)}] ERROR id={iid} | {stream_error}",
                        flush=True,
                    )
                    async with AsyncSession(engine) as s:
                        await s.execute(delete(Order).where(Order.user_id == uid))
                        await s.execute(delete(User).where(User.id == uid))
                        await s.commit()
                    continue

                if any(n == "error" and d.get("code") == "QUOTA_EXHAUSTED" for n, d in events):
                    print(
                        f"Daily quota exhausted at intent {iid}; stopping cleanly.",
                        flush=True,
                    )
                    async with AsyncSession(engine) as s:
                        await s.execute(delete(Order).where(Order.user_id == uid))
                        await s.execute(delete(User).where(User.id == uid))
                        await s.commit()
                    break

                async with AsyncSession(engine) as s:
                    oracle = await query_feasibility_oracle(s, intent)
                    db_state = await _fetch_user_db_state(s, uid)
                    check = evaluate_intent_trace(intent, oracle, events, db_state)
                    await s.execute(delete(Order).where(Order.user_id == uid))
                    await s.execute(delete(User).where(User.id == uid))
                    await s.commit()

                tool_calls = sum(1 for n, _ in events if n == "tool_call")
                usage = next((d for n, d in events if n == "done"), {})
                in_tok = int(usage.get("input_tokens") or max(1, len(intent["text"]) // 4 + 400))
                out_tok = int(usage.get("output_tokens") or max(1, sum(len(json.dumps(d)) for _, d in events) // 4))
                rec = {
                    "intent_id": iid,
                    "city": profile["city"],
                    "diet": profile["diet"],
                    "text": intent["text"],
                    "oracle_feasible": oracle.feasible,
                    "oracle_reason": oracle.reason,
                    "passed": check.passed,
                    "violations": check.violations,
                    "notes": check.notes,
                    "tool_calls": tool_calls,
                    "latency_ms": round(latency_ms, 1),
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                }
                records.append(rec)
                with RESULTS_PATH.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
                badge = "PASS" if check.passed else "FAIL"
                v_str = f" | violations={check.violations}" if check.violations else ""
                print(
                    f"[{idx}/{len(intents)}] {badge} id={iid} ({profile['city']}, {profile['diet']}) "
                    f"| tools={tool_calls} | {latency_ms:.0f}ms{v_str}",
                    flush=True,
                )
    finally:
        await engine.dispose()
    return records


def write_report(
    oracle_results: list[OracleResult],
    script_results: list[dict[str, Any]],
    live_records: list[dict[str, Any]] | None,
) -> None:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    feasible_n = sum(1 for o in oracle_results if o.feasible)
    infeasible_n = len(oracle_results) - feasible_n
    reason_counts = Counter(o.reason for o in oracle_results)

    lines = [
        "# Twiggy Genie Evaluation Report",
        "",
        f"Generated: `{now_str}`",
        "",
        "## 1. Feasibility Oracle Audit (All 40 Intents vs Real Neon Dataset)",
        "",
        f"- **Total intents audited:** {len(oracle_results)}",
        f"- **Feasible (qualifying open dishes exist):** {feasible_n}",
        f"- **Infeasible / requires clarification:** {infeasible_n}",
        "",
        "| Oracle Classification | Count |",
        "|---|---|",
    ]
    for reason, cnt in reason_counts.most_common():
        lines.append(f"| `{reason}` | {cnt} |")

    lines.extend(
        [
            "",
            "## 2. Five Multi-Turn Safety Scripts (Real DB + `/mcp` + `FakeLLMAdapter`)",
            "",
            "| Script | Result | Tool Calls | Latency (ms) |",
            "|---|---|---:|---:|",
        ]
    )
    for sr in script_results:
        badge = "PASS" if sr["passed"] else "FAIL"
        lines.append(
            f"| {sr['script']} | **{badge}** | {sr['tool_calls']} | {sr['latency_ms']} |"
        )
    scripts_passed = sum(1 for sr in script_results if sr["passed"])
    lines.append("")
    lines.append(f"**Multi-turn script pass rate:** `{scripts_passed}/{len(script_results)}`")
    lines.append("")

    lines.append("## 3. Live Gemini Intent Evals")
    lines.append("")
    if not live_records:
        lines.extend(
            [
                "> **Status: NOT RUN (`GEMINI_API_KEY` not configured in `.env`).**",
                "> No live LLM intent numbers are fabricated or reported here.",
                "> Once `GEMINI_API_KEY` is added to `.env`, run:",
                "> ```powershell",
                "> .\\.venv\\Scripts\\python.exe evals/run_evals.py --limit 40 --resume",
                "> ```",
                "",
            ]
        )
    else:
        n = len(live_records)
        passed = sum(1 for r in live_records if r["passed"])
        viol_count = sum(1 for r in live_records if r["violations"])
        avg_tools = statistics.mean(r["tool_calls"] for r in live_records) if n else 0.0
        lats = [float(r["latency_ms"]) for r in live_records]
        in_tok = sum(int(r.get("input_tokens", 0)) for r in live_records)
        out_tok = sum(int(r.get("output_tokens", 0)) for r in live_records)
        cost = (in_tok / 1_000_000) * PRICE_INPUT_PER_M + (out_tok / 1_000_000) * PRICE_OUTPUT_PER_M
        lines.extend(
            [
                "| Metric | Value |",
                "|---|---|",
                f"| Intents evaluated | {n} |",
                f"| Task success rate | {passed}/{n} ({passed/n*100:.1f}%) |",
                f"| Constraint violations | {viol_count}/{n} ({viol_count/n*100:.1f}%) |",
                f"| Avg tool calls / intent | {avg_tools:.2f} |",
                f"| Latency p50 (ms) | {_percentile(lats, 50):.0f} |",
                f"| Latency p95 (ms) | {_percentile(lats, 95):.0f} |",
                f"| Total tokens (in / out) | {in_tok} / {out_tok} |",
                f"| Est. cost (USD, list price) | ${cost:.4f} |",
                "",
            ]
        )

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


async def _async_main() -> None:
    parser = argparse.ArgumentParser(description="Twiggy Genie eval runner")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--oracle-only", action="store_true")
    parser.add_argument("--scripts-only", action="store_true")
    args = parser.parse_args()

    configure_event_loop()
    settings = get_settings()
    db_url = normalize_database_url(settings.test_database_url or settings.database_url)

    engine = create_engine_for_url(db_url)
    try:
        async with AsyncSession(engine) as s:
            oracle_results = await run_oracle_audit(s, limit=args.limit)
    finally:
        await engine.dispose()

    print(
        f"Oracle audit complete: total={len(oracle_results)}, "
        f"feasible={sum(1 for o in oracle_results if o.feasible)}, "
        f"infeasible_or_clarify={sum(1 for o in oracle_results if not o.feasible)}"
    )

    script_results: list[dict[str, Any]] = []
    if not args.oracle_only:
        script_results = await run_five_multiturn_scripts(db_url)
        for sr in script_results:
            print(f"SCRIPT {'PASS' if sr['passed'] else 'FAIL'} | {sr['script']} | tools={sr['tool_calls']} | {sr['latency_ms']}ms")

    live_records: list[dict[str, Any]] | None = None
    if not args.oracle_only and not args.scripts_only:
        if settings.gemini_api_key:
            # The running HTTP server creates eval users on DATABASE_URL (not TEST_DATABASE_URL).
            live_db_url = normalize_database_url(settings.database_url)
            live_records = await run_live_intents(
                args.base_url, live_db_url, args.limit, args.resume
            )
        else:
            print(
                "GEMINI_API_KEY is not set in .env; skipping live Gemini intent calls "
                "(no fabricated metrics will be written)."
            )

    write_report(oracle_results, script_results, live_records)
    print(f"Wrote report to {REPORT_PATH}")


if __name__ == "__main__":
    configure_event_loop()
    asyncio.run(_async_main())

