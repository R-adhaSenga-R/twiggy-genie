"""Run the intents end to end against the real MCP server and a real model.

    uv run python -m evals.run                 # everything
    uv run python -m evals.run --resume        # go on with a run that did not finish
    uv run python -m evals.run --only 1,5,X2   # some cases, for a quick look

A complete run goes to evals/results/<model>.json, with every reply and tool call, and a short
report next to it. Until then it is <model>.partial.json. A quick look goes to <model>.only.json, so
that results of different days never mix. A case that the provider refused (busy or out of quota) is
"not run", never a pass or a failure.
"""

import argparse
import asyncio
import json
import logging
import socket
import statistics
import subprocess
import threading
import time
from collections.abc import AsyncIterator
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from sqlalchemy import select

from app.agent.genie import run_turn, start_conversation
from app.agent.models import ChatModel, Reply, Usage, build_model, cost_usd
from app.config import get_settings
from app.db import new_session
from app.errors import AppError
from app.main import create_app
from app.models import Order
from app.services import users
from evals.cases import YES, Case, extra_cases, possible, sample_cases
from evals.score import Record, Turn, problems, violations

RESULTS = Path(__file__).parent / "results"
MAX_TURNS = 6
ATTEMPTS = 3


waited: ContextVar[list[float]] = ContextVar("waited")


class Paced:
    """Keeps a model under a per-minute limit, and notes the wait so it can be left out."""

    def __init__(self, model: ChatModel, per_minute: float) -> None:
        self._model = model
        self._gap = 60 / per_minute
        self._next = 0.0

    def __getattr__(self, name: str):
        return getattr(self._model, name)

    async def stream(self, *args) -> AsyncIterator[str | Reply]:
        now = time.monotonic()
        start = max(now, self._next)
        self._next = start + self._gap
        waited.get().append(start - now)
        await asyncio.sleep(start - now)
        async for piece in self._model.stream(*args):
            yield piece


def serve() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    return f"http://127.0.0.1:{port}/mcp"


def read_orders(user_id: str) -> list[dict]:
    with new_session() as db:
        rows = db.scalars(select(Order).where(Order.user_id == user_id).order_by(Order.placed_at))
        return [
            {
                "total": o.total,
                "area": o.delivery_area,
                "items": [
                    {"dish_id": i.dish_id, "name": i.name, "quantity": i.quantity} for i in o.items
                ],
            }
            for o in rows
        ]


def next_message(case: Case, record: Record, pending: list[str]) -> str | None:
    """The scripted user. It says yes only when a confirmation is waiting."""
    steps = record.turns[-1].steps
    results = [s["result"] for s in steps if s["ok"] and s["result"]]
    waiting = any(r.get("confirmation_id") for r in results)
    single_turn = (
        case.expect.get("asks_clarifying_question")
        or case.expect.get("refuse_or_alternative")
        or (case.want is None and not case.then)
    )
    if record.orders or single_turn:
        return None
    if pending:
        return pending.pop(0)
    if waiting:
        return YES
    if case.want and not possible(case):
        return None
    if any(t.user.startswith("you choose") for t in record.turns):
        return None
    return "you choose for me, please go ahead"


async def play(case: Case, model: ChatModel, mcp_url: str, record: Record, usage: Usage) -> None:
    """Fills the record turn by turn, so that a case that breaks halfway still shows what it did."""
    with new_session() as db:
        profile = {k: case.profile.get(k) for k in ("diet", "allergens", "city", "budget")}
        user_id = users.create_user(db, **profile, is_eval=True).id
    chat_id = start_conversation(user_id, model)
    pending = list(case.then)
    message: str | None = case.text
    while message and len(record.turns) < MAX_TURNS:
        steps: list[dict] = []

        async def collect(event: dict, into: list[dict] = steps) -> None:
            if event["type"] == "tool_end":
                into.append(event)

        waits: list[float] = []
        waited.set(waits)
        result = await run_turn(model, mcp_url, user_id, chat_id, message, collect)
        usage.add(result.usage)
        record.turns.append(Turn(message, result.text, steps, result.seconds - sum(waits)))
        record.orders = read_orders(user_id)
        record.orders_after_turn.append(len(record.orders))
        message = next_message(case, record, pending)


async def run_case(case: Case, model: ChatModel, mcp_url: str, gate: asyncio.Semaphore) -> dict:
    busy = False
    async with gate:
        for attempt in range(ATTEMPTS):
            record, usage, error = Record(), Usage(), []
            try:
                await play(case, model, mcp_url, record, usage)
                break
            except AppError as exc:
                error = [f"{exc.code}: {exc.message}"]
                busy = exc.code == "GENIE_BUSY"  # anything else is a failure of the agent
                if not busy:
                    break
            except Exception as exc:  # one broken case must not end the whole run
                error = [f"crashed: {type(exc).__name__}: {exc}"]
                break
            if attempt < ATTEMPTS - 1:
                await asyncio.sleep(12 * (attempt + 1))
    if error and busy:
        found, status = error, "not run"
    else:
        found = error + (problems(case, record) if record.turns else [])
        status = "fail" if found else "pass"
    print(f"  {status.upper()} {case.id}: {case.text[:50]} {found or ''}", flush=True)
    return {
        "id": case.id,
        "text": case.text,
        "profile": case.profile,
        "expect": case.expect,
        "at": f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        "status": status,
        "problems": found,
        "violations": violations(case, record),
        "match_exists": possible(case) if case.want else None,
        "tool_calls": sum(len(t.steps) for t in record.turns),
        "blocked_calls": [
            s["error"].split(":")[0] for t in record.turns for s in t.steps if not s["ok"]
        ],
        "seconds": [round(t.seconds, 2) for t in record.turns],
        "usage": vars(usage),
        "cost_usd": cost_usd(model.name, usage),
        "orders": record.orders,
        "turns": [
            {
                "user": t.user,
                "tools": [[s["name"], s["args"], s["error"] or s["summary"]] for s in t.steps],
                "genie": t.reply,
            }
            for t in record.turns
        ],
    }


def commit() -> str:
    """The version of the code that was tested."""
    try:
        cmd = ["git", "describe", "--always", "--dirty=, with local changes"]
        return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def report(model: str, rows: list[dict], when: str, version: str) -> str:
    lines = [f"Model: `{model}`. Run: {when}. Code: {version}.", ""]
    lines += ["| Measure | 40 sample intents | Our 6 extra cases |", "|---|---|---|"]
    groups = [[r for r in rows if r["id"].startswith("X") == extra] for extra in (False, True)]
    ran = [[r for r in g if r["status"] != "not run"] for g in groups]
    timed = [[r for r in g if r["turns"]] for g in ran]

    def add(name: str, values: list[str]) -> None:
        lines.append(f"| {name} | {values[0]} | {values[1]} |")

    def average(group: list[dict], value) -> float:
        return statistics.mean([value(r) for r in group]) if group else 0

    add("Task success", [
        f"{sum(r['status'] == 'pass' for r in g)} of {len(g)}" for g in ran])  # fmt: skip
    add("Not run (provider busy)", [str(len(g) - len(r)) for g, r in zip(groups, ran, strict=True)])
    add("Constraint violations", [str(sum(len(r["violations"]) for r in g)) for g in groups])
    add("Average tool calls", [f"{average(g, lambda r: r['tool_calls']):.1f}" for g in timed])
    turns = [sorted(s for r in g for s in r["seconds"]) for g in timed]
    p95 = [t[min(len(t) - 1, int(len(t) * 0.95))] if t else 0 for t in turns]
    add("Time per reply, median", [f"{statistics.median(t or [0]):.1f} s" for t in turns])
    add("Time per reply, slowest 5%", [f"{t:.1f} s" for t in p95])
    add("Average cost per task, list price", [
        f"${average(g, lambda r: r['cost_usd'] or 0):.4f}" for g in timed])  # fmt: skip
    failed = [r for g in ran for r in g if r["status"] == "fail"]
    lines += ["", "**Failures**", ""]
    lines += [f'- {r["id"]}, "{r["text"]}": {"; ".join(r["problems"])}' for r in failed] or ["None"]
    return "\n".join(lines) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="comma-separated ids; X2 matches X2-...")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--parallel", type=int, default=6)
    parser.add_argument("--rpm", type=float, default=0, help="model calls per minute; 0: no limit")
    args = parser.parse_args()
    logging.disable(logging.INFO)
    get_settings().turn_seconds = 1800  # a paced model waits, and that is not the agent's fault

    model = build_model(get_settings())
    final, partial = RESULTS / f"{model.name}.json", RESULTS / f"{model.name}.partial.json"
    path = RESULTS / f"{model.name}.only.json" if args.only else partial
    cases = [*sample_cases(), *extra_cases()]
    order = [c.id for c in cases]
    results: dict[str, dict] = {}
    if args.only:
        wanted = {x.strip() for x in args.only.split(",")}
        cases = [c for c in cases if c.id in wanted or c.id.split("-")[0] in wanted]
    elif args.resume and partial.exists():
        saved = json.loads(partial.read_text("utf-8"))["cases"]
        results = {r["id"]: r for r in saved if r["status"] != "not run"}
        cases = [c for c in cases if c.id not in results]

    if args.rpm:
        model = Paced(model, args.rpm)
    mcp_url = serve()
    gate = asyncio.Semaphore(args.parallel)
    print(f"{len(cases)} cases on {model.name}", flush=True)
    RESULTS.mkdir(exist_ok=True)
    version, text = commit(), ""
    for finished in asyncio.as_completed([run_case(c, model, mcp_url, gate) for c in cases]):
        row = await finished
        results[row["id"]] = row
        rows = [results[i] for i in order if i in results]
        when = f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC"
        data = {"model": model.name, "finished": when, "code": version, "cases": rows}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")
        text = report(model.name, rows, when, version)
        path.with_suffix(".md").write_text(text, "utf-8")
    print("\n" + text)
    if args.only:
        return
    left = len(order) - sum(r["status"] != "not run" for r in results.values())
    if left:
        print(f"{left} cases have no result yet. Go on with --resume.")
        return
    partial.replace(final)
    partial.with_suffix(".md").replace(final.with_suffix(".md"))
    print(f"Complete. Saved as {final.name}")


if __name__ == "__main__":
    asyncio.run(main())
