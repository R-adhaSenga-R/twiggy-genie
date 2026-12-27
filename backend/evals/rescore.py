"""Apply today's checks to a saved run: uv run python -m evals.rescore FILE

A saved run holds one short line for each tool call. That is enough to rebuild what is scored.
"""

import json
import re
import sys
from pathlib import Path

from evals.cases import Row, extra_cases, sample_cases
from evals.score import Record, Turn, problems

CASES = {c.id: c for c in [*sample_cases(), *extra_cases()]}


def _step(name: str, args: Row, line: str) -> Row:
    """One saved call, for example ["preview_order", {}, "Prepared the order preview: ₹272"]."""
    result: Row = {}
    if found := re.match(r"Cart: (\d+) × (.+)", line):
        item = {"dish_id": args["dish_id"], "name": found[2], "quantity": int(found[1])}
        result = {"items": [item], "blocking_issues": []}
    elif found := re.match(r"Prepared the order preview: ₹(\d+)", line):
        cart = {"items": [], "blocking_issues": [], "total": int(found[1])}
        result = {"confirmation_id": "saved", "cart": cart}
    elif line.startswith("Placed order"):
        result = {"result": "ORDER_CREATED"}
    elif line == "Asked for a second confirmation":
        result = {"result": "SECOND_CONFIRMATION_REQUIRED", "confirmation_id": "saved"}
    refused = re.match(r"[A-Z_]{5,}: |\d+ validation error|Unknown tool|Error executing", line)
    return {"name": name, "ok": not refused, "result": result, "error": line if refused else None}


def rebuild(row: Row) -> Record:
    turns = [Turn(t["user"], t["genie"], [_step(*s) for s in t["tools"]], 0) for t in row["turns"]]
    return Record(turns, row["orders"])


def rescore(path: Path) -> tuple[list[int], dict[str, list[str]]]:
    """Passed and played cases, for the samples and then for the extra cases, and the problems."""
    counts = [0, 0, 0, 0]
    found = {}
    for row in json.loads(path.read_text("utf-8"))["cases"]:
        if row["status"] == "not run":
            continue
        wrong = problems(CASES[row["id"]], rebuild(row)) if row.get("turns") else row["problems"]
        extra = 2 * row["id"].startswith("X")
        counts[extra] += not wrong
        counts[extra + 1] += 1
        if wrong:
            found[row["id"]] = sorted(set(wrong))
    return counts, found


if __name__ == "__main__":
    counts, found = rescore(Path(sys.argv[1]))
    for case_id, wrong in found.items():
        print(case_id, "; ".join(wrong))
    print("{} of {} sample intents, {} of {} extra cases".format(*counts))
