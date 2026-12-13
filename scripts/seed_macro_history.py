#!/usr/bin/env python3
"""Write public-data/macro-history-seed.json: the warning-sign count R on each
day before publish_macro.py kept its own history (ADR 0025 addendum 2).

The private state file holds only the latest reading, but every refresh was a
commit, so the data repo's git log has the rest. Only {date, R} leaves it: R is
the published throttle, the same number the page already shows. Dates are the
commit's UTC day, as the Action's own runs use, and the last commit of a day
wins. A one-off; rerunning it only refreshes the seed.

Usage (from the public repo's root):
    python -m scripts.seed_macro_history --data /path/to/leaps-hunter-data [--out public-data/macro-history-seed.json]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from scripts.publish_macro import SEED_KIND, dumps, merge_history

STATE = "state/macro-latest.json"


def _git(data: Path, *args: str) -> str:
    env = {**os.environ, "TZ": "UTC"}
    return subprocess.run(["git", "-C", str(data), *args], check=True, capture_output=True,
                          text=True, env=env).stdout


def history_from_git(data: Path) -> list[dict]:
    seen: dict[str, int] = {}
    log = _git(data, "log", "--format=%H %cd", "--date=format-local:%Y-%m-%d", "--", STATE)
    for line in log.splitlines():  # newest first, so the first commit seen for a day is its last
        sha, day = line.split()
        if day in seen:
            continue
        try:
            m = json.loads(_git(data, "show", f"{sha}:{STATE}"))
        except (subprocess.CalledProcessError, ValueError):
            continue
        R = (m.get("restricted_regime") or {}).get("R")
        if isinstance(R, int):
            seen[day] = R
    return merge_history([{"date": d, "R": r} for d, r in seen.items()])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path("public-data/macro-history-seed.json"))
    a = ap.parse_args(argv)
    history = history_from_git(a.data)
    doc = {
        "schema_version": 1,
        "kind": SEED_KIND,
        "note": "Warning-sign count R per day before publish_macro.py kept its own history. "
                "Written once by scripts/seed_macro_history.py.",
        "history": history,
    }
    a.out.write_text(dumps(doc))
    print(f"wrote {a.out}: {len(history)} days, {history[0]['date'] if history else '-'} to "
          f"{history[-1]['date'] if history else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
