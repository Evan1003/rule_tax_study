"""Sample the 100 MBPP+ tasks (seed 42) and pre-compute ground-truth outputs.

  python src/tasks.py            -> data/tasks.pkl, data/tasks_meta.json

Eligibility (fixed before any model output was seen):
  * not one of EvalPlus' four special-oracle MBPP tasks;
  * the canonical solution imports only the Python standard library and does no file I/O;
  * the canonical solution reproduces its own outputs and passes our sandbox.
"""

from __future__ import annotations

import ast
import json
import pickle
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from evalplus.data import get_mbpp_plus
from evalplus.eval import MBPP_OUTPUT_NOT_NONE_TASKS, MBPP_OUTPUT_SET_EQ_TASKS

from common import DATA, SEED, TASKS_PKL
from sandbox import run_job

SPECIAL = {"are_equivalent", "sum_div", "surface_Area", "digit_distance_nums"}
N_TASKS = 100


def imports_ok(code: str) -> bool:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [(node.module or "").split(".")[0]]
        else:
            continue
        if any(m not in sys.stdlib_module_names for m in mods):
            return False
    return "open(" not in code


def task_text(prompt: str) -> str:
    return prompt.strip().strip('"').strip().strip('"').strip()


def prepare(p: dict) -> dict | None:
    code = p["prompt"] + p["canonical_solution"]
    inputs = list(p["base_input"]) + list(p["plus_input"])
    gen = run_job({"kind": "gen", "code": code, "entry_point": p["entry_point"], "inputs": inputs}, timeout=120)
    if not gen.get("load_ok") or "outputs" not in gen:
        return None
    t = {"task_id": p["task_id"], "entry_point": p["entry_point"], "text": task_text(p["prompt"]),
         "canonical": code, "inputs": inputs, "n_base": len(p["base_input"]), "expected": gen["outputs"],
         "atol": p["atol"], "set_eq": sorted(MBPP_OUTPUT_SET_EQ_TASKS), "not_none": sorted(MBPP_OUTPUT_NOT_NONE_TASKS)}
    chk = run_job({"kind": "check", "code": code, "entry_point": t["entry_point"], "inputs": inputs,
                   "expected": t["expected"], "atol": t["atol"], "set_eq": t["set_eq"], "not_none": t["not_none"],
                   "fast": True}, timeout=120)
    return t if chk.get("passed") else None


def main() -> None:
    probs = get_mbpp_plus()
    elig = [p for k, p in sorted(probs.items(), key=lambda kv: int(kv[0].split("/")[1]))
            if p["entry_point"] not in SPECIAL and imports_ok(p["prompt"] + p["canonical_solution"])]
    rng = random.Random(SEED)
    order = elig[:]
    rng.shuffle(order)
    chosen, dropped = [], []
    with ThreadPoolExecutor(8) as ex:
        # prepare in shuffled order until N_TASKS valid tasks exist (deterministic: keep shuffled order)
        prepared = list(ex.map(prepare, order[: N_TASKS + 40]))
    for p, t in zip(order[: N_TASKS + 40], prepared):
        if t is None:
            dropped.append(p["task_id"])
        elif len(chosen) < N_TASKS:
            chosen.append(t)
    DATA.mkdir(exist_ok=True)
    TASKS_PKL.write_bytes(pickle.dumps(chosen))
    meta = {"n_mbpp_plus": len(probs), "n_eligible": len(elig), "n_chosen": len(chosen),
            "dropped_in_preparation": dropped, "task_ids": [t["task_id"] for t in chosen],
            "mean_tests_per_task": sum(len(t["inputs"]) for t in chosen) / len(chosen)}
    (DATA / "tasks_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in meta.items() if k != "task_ids"}, indent=1))


if __name__ == "__main__":
    main()
