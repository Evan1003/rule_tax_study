"""Score raw outputs: functional correctness (MBPP+ base+plus) and compliance with all 30 rules.

  python src/score.py [--regimes R1,R2,R3,R4]   -> results/scored_<regime>.jsonl

Compliance is computed for all 30 rules on every output, so n=0 outputs give the *natural*
compliance rate of each rule. Results are cached by (code hash) and the scorer is resumable.
"""

from __future__ import annotations

import argparse
import hashlib
import threading
import json
import pickle
import time
from concurrent.futures import ThreadPoolExecutor

from common import RESULTS, TASKS_PKL, all_trials, append_jsonl, extract_code, load_tasks, read_jsonl
from rules import check_all
from sandbox import run_job
from timing import TIMES, limit_for

_lock = threading.Lock()  # appends from worker threads must not interleave


class SandboxCrash(RuntimeError):
    """The sandbox wrote no result even after retries; the trial is left unscored for a later run."""


def score_one(rec: dict, trial: dict, task: dict, limit: float = 60.0) -> dict:
    code, how = extract_code(rec.get("text", ""))
    job = {"kind": "check", "code": code, "entry_point": task["entry_point"], "inputs": task["inputs"],
           "expected": task["expected"], "atol": task["atol"], "set_eq": task["set_eq"],
           "not_none": task["not_none"], "fast": True}
    r = run_job(job, timeout=limit)
    for wait in (5, 20, 60):  # 2026-12-06: the sandbox process itself died (low memory), not the candidate
        if not r.get("crashed"):
            break
        time.sleep(wait)
        r = run_job(job, timeout=limit)
    if r.get("crashed"):
        raise SandboxCrash(rec["trial_id"])
    comply = check_all(code, task["entry_point"], r.get("dyn") or {})
    asked = [k for k in trial["rules"] if not k.startswith("X")]  # X* = irrelevant control rules (block F)
    return {
        "trial_id": rec["trial_id"], "regime": rec["regime"], "block": trial["block"], "task_id": trial["task_id"],
        "n": trial["n"], "comp": trial["comp"], "lang": trial["lang"], "rules": asked,
        "channel": trial.get("channel", "system"), "rep": trial.get("rep", 1), "pair": trial.get("pair"),
        # dynamic rules (M6, M7, M11) cannot be judged when the module does not load
        "dyn_determinable": bool(r.get("load_ok")),
        "code_how": how, "code_sha": hashlib.sha256(code.encode()).hexdigest()[:16],
        "syntax_ok": comply is not None and r.get("load_ok") is not None and not (
            r.get("load_ok") is False and "SyntaxError" in str(r.get("error", ""))),
        "load_ok": bool(r.get("load_ok")), "timeout": bool(r.get("timeout")),
        "pass": bool(r.get("passed")), "n_pass": r.get("n_pass"), "n_total": r.get("n_total"),
        "first_fail": r.get("first_fail"), "load_error": r.get("error"),
        "comply_all30": comply,
        "comply": {k: comply[k] for k in asked},
        "comply_rate": (sum(comply[k] for k in asked) / len(asked)) if asked else None,
        "comply_every": all(comply[k] for k in asked) if asked else None,
        "loc": len([x for x in code.splitlines() if x.strip()]),
        "answer_tokens": rec.get("answer_tokens"), "reasoning_tokens": rec.get("reasoning_tokens"),
        "finish_reason": rec.get("finish_reason"), "time_limit": round(limit, 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regimes", default="R1,R2,R3,R4")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    tasks = {t["task_id"]: t for t in load_tasks()}
    trials = {t["trial_id"]: t for t in all_trials()}
    times = json.loads(TIMES.read_text(encoding="utf-8"))
    for reg in a.regimes.split(","):
        raw = [r for r in read_jsonl(RESULTS / f"raw_{reg}.jsonl") if not r.get("error")]
        out = RESULTS / f"scored_{reg}.jsonl"
        done = {r["trial_id"] for r in read_jsonl(out)}
        todo = [r for r in raw if r["trial_id"] not in done]
        print(f"{reg}: {len(raw)} raw, {len(done)} scored, {len(todo)} to score", flush=True)

        held, crashed = [], []

        def job(rec):
            tr = trials[rec["trial_id"]]
            try:
                s = score_one(rec, tr, tasks[tr["task_id"]], limit_for(tr["task_id"], times))
            except SandboxCrash:
                crashed.append(rec["trial_id"])
                return
            if s["timeout"]:
                held.append(rec)  # re-checked serially below: CPU contention must not cause a failure
            else:
                with _lock:
                    append_jsonl(out, s)

        with ThreadPoolExecutor(a.workers) as ex:
            list(ex.map(job, todo))
        for rec in held:
            tr = trials[rec["trial_id"]]
            try:
                s = score_one(rec, tr, tasks[tr["task_id"]], limit_for(tr["task_id"], times))
            except SandboxCrash:
                crashed.append(rec["trial_id"])
                continue
            s["serial_recheck"] = True
            append_jsonl(out, s)
        print(f"{reg}: {len(held)} parallel timeouts re-checked serially, "
              f"{sum(1 for r in read_jsonl(out) if r.get('serial_recheck') and not r['timeout'])} passed the limit when run alone",
              flush=True)
        if crashed:
            print(f"{reg}: {len(crashed)} trials left unscored because the sandbox crashed; rerun score.py", flush=True)


if __name__ == "__main__":
    main()
