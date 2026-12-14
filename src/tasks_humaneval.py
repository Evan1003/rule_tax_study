"""Stage 6.2: sample 100 HumanEval+ tasks (seed 42), pre-compute outputs and time limits.

  python src/tasks_humaneval.py   -> data/tasks_he.pkl, data/tasks_he_meta.json,
                                     adds HumanEval/* entries to data/canon_times.json
Eligibility (docs/followup_design.md, 6.2): the prompt has no import and exactly one function definition;
the canonical solution imports only the standard library and does no file I/O; not HumanEval/32
(special oracle); the canonical solution reproduces its own outputs and passes our sandbox.
"""

from __future__ import annotations

import ast
import json
import pickle
import random
import time
from concurrent.futures import ThreadPoolExecutor

from evalplus.data import get_human_eval_plus

from common import DATA, SEED, TASKS_HE_PKL
from sandbox import run_job
from tasks import imports_ok
from timing import TIMES

N_TASKS = 100
SPECIAL = {"HumanEval/32"}


def eligible(p: dict) -> bool:
    if p["task_id"] in SPECIAL:
        return False
    tree = ast.parse(p["prompt"])
    defs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    imps = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    return len(defs) == 1 and not imps and imports_ok(p["prompt"] + p["canonical_solution"])


def prepare(p: dict) -> dict | None:
    code = p["prompt"] + p["canonical_solution"]
    inputs = list(p["base_input"]) + list(p["plus_input"])
    gen = run_job({"kind": "gen", "code": code, "entry_point": p["entry_point"], "inputs": inputs}, timeout=300)
    if not gen.get("load_ok") or "outputs" not in gen:
        return None
    text = "Implement this function:\n\n```python\n" + p["prompt"].strip("\n") + "\n```"
    t = {"task_id": p["task_id"], "entry_point": p["entry_point"], "text": text, "canonical": code,
         "inputs": inputs, "n_base": len(p["base_input"]), "expected": gen["outputs"], "atol": p["atol"],
         "set_eq": [], "not_none": []}
    chk = run_job({"kind": "check", "code": code, "entry_point": t["entry_point"], "inputs": inputs,
                   "expected": t["expected"], "atol": t["atol"], "set_eq": [], "not_none": [], "fast": True},
                  timeout=300)
    return t if chk.get("passed") else None


def main() -> None:
    probs = get_human_eval_plus()
    elig = [p for k, p in sorted(probs.items(), key=lambda kv: int(kv[0].split("/")[1])) if eligible(p)]
    order = elig[:]
    random.Random(SEED).shuffle(order)
    with ThreadPoolExecutor(2) as ex:
        prepared = list(ex.map(prepare, order))
    chosen, dropped = [], []
    for p, t in zip(order, prepared):
        if t is None:
            dropped.append(p["task_id"])
        elif len(chosen) < N_TASKS:
            chosen.append(t)
    TASKS_HE_PKL.write_bytes(pickle.dumps(chosen))
    # time limits, measured serially (same rule as src/timing.py)
    times = json.loads(TIMES.read_text(encoding="utf-8"))
    for t in chosen:
        job = {"kind": "check", "code": t["canonical"], "entry_point": t["entry_point"], "inputs": t["inputs"],
               "expected": t["expected"], "atol": t["atol"], "set_eq": [], "not_none": [], "fast": True}
        best = None
        for _ in range(2):
            t0 = time.perf_counter()
            r = run_job(job, timeout=600)
            el = time.perf_counter() - t0
            assert r.get("passed"), t["task_id"]
            best = el if best is None else min(best, el)
        times[t["task_id"]] = round(best, 2)
    tmp = TIMES.with_suffix(".tmp")
    tmp.write_text(json.dumps(times, indent=1), encoding="utf-8")
    tmp.replace(TIMES)
    meta = {"n_humaneval_plus": len(probs), "n_eligible": len(elig), "n_chosen": len(chosen),
            "dropped_in_preparation": dropped, "task_ids": [t["task_id"] for t in chosen],
            "mean_tests_per_task": sum(len(t["inputs"]) for t in chosen) / len(chosen)}
    (DATA / "tasks_he_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in meta.items() if k != "task_ids"}, indent=1))


if __name__ == "__main__":
    main()
