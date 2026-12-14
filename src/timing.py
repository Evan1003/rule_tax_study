"""Per-task time limits (validity review): measure each canonical solution's run time serially.

EvalPlus limits each test to max(1 s, 4 x ground-truth time). Our sandbox runs the whole suite in
one process, so the per-task wall-clock limit is
    limit = max(MIN_LIMIT, FACTOR x canonical suite time)
measured serially on this machine. Trials that time out under parallel scoring are re-checked
serially (score.py) so CPU contention can never cause a spurious failure.

  python src/timing.py     -> data/canon_times.json
"""

from __future__ import annotations

import json
import pickle
import time

from common import DATA, TASKS_PKL
from sandbox import run_job

MIN_LIMIT, FACTOR = 30.0, 5.0
TIMES = DATA / "canon_times.json"


def limit_for(task_id: str, times: dict) -> float:
    return max(MIN_LIMIT, FACTOR * times.get(task_id, MIN_LIMIT))


def main() -> None:
    out = {}
    for t in pickle.loads(TASKS_PKL.read_bytes()):
        job = {"kind": "check", "code": t["canonical"], "entry_point": t["entry_point"], "inputs": t["inputs"],
               "expected": t["expected"], "atol": t["atol"], "set_eq": t["set_eq"], "not_none": t["not_none"],
               "fast": True}
        best = None
        for _ in range(2):  # best of two serial runs
            t0 = time.perf_counter()
            r = run_job(job, timeout=600)
            el = time.perf_counter() - t0
            assert r.get("passed"), t["task_id"]
            best = el if best is None else min(best, el)
        out[t["task_id"]] = round(best, 2)
    TIMES.write_text(json.dumps(out, indent=1), encoding="utf-8")
    slow = sorted(out.items(), key=lambda kv: -kv[1])[:5]
    print("slowest canonical suites (s):", slow, "| limits:", [(k, limit_for(k, out)) for k, _ in slow])


if __name__ == "__main__":
    main()
