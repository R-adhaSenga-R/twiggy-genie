"""Apply today's wording checks to a saved run: uv run python -m evals.rescore FILE"""

import json
import sys
from pathlib import Path

from evals.cases import extra_cases, sample_cases
from evals.score import reply_problems

cases = {c.id: c for c in [*sample_cases(), *extra_cases()]}
rows = json.loads(Path(sys.argv[1]).read_text("utf-8"))["cases"]
passed = {True: 0, False: 0}
for row in rows:
    turns = [
        (
            t["user"],
            t["genie"],
            any(s[0] == "preview_order" or "second confirmation" in s[2] for s in t["tools"]),
        )
        for t in row["turns"]
    ]
    found = row["problems"] + reply_problems(cases[row["id"]], turns)
    passed[row["id"].startswith("X")] += not found
    if found:
        print(row["id"], "; ".join(sorted(set(found))))
print(f"{passed[False]} of 40 sample intents, {passed[True]} of 6 extra cases")
