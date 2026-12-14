"""Per-task joint-satisfiability check (validity review item 3).

For every task, try to obtain ONE module that passes all MBPP+ tests AND complies with all 30
rules. A model writes the module with all 30 rules in the system prompt; if the result fails,
it receives the list of violated rules and the first failing test, and may repair it (up to
`--rounds` repairs). A task is *feasible* once any attempt succeeds; the witness module is saved,
so feasibility is verifiable independently of the model that found it.

  python src/feasibility.py [--model gpt-5-mini --effort medium --rounds 3]
Output: results/feasibility.jsonl  (one line per task: feasible, attempts, witness code)
"""

from __future__ import annotations

import argparse
import os
import pickle
import threading
from concurrent.futures import ThreadPoolExecutor

from openai import OpenAI

from common import RESULTS, TASKS_PKL, append_jsonl, extract_code, load_env, read_jsonl
from prompts import system_prompt, user_prompt
from rules import RULE, RULE_IDS, check_all
from sandbox import run_job

_lock = threading.Lock()


def evaluate(code: str, task: dict) -> tuple[bool, list[str], str | None]:
    r = run_job({"kind": "check", "code": code, "entry_point": task["entry_point"], "inputs": task["inputs"],
                 "expected": task["expected"], "atol": task["atol"], "set_eq": task["set_eq"],
                 "not_none": task["not_none"], "fast": True}, timeout=60)
    comply = check_all(code, task["entry_point"], r.get("dyn") or {})
    violated = [k for k in RULE_IDS if not comply[k]]
    test_msg = None
    if not r.get("passed"):
        if r.get("timeout"):
            test_msg = "The module timed out (over 60 s for the whole test suite); it is far too slow."
        elif not r.get("load_ok"):
            test_msg = f"The module failed to load: {r.get('error')}"
        else:
            i, err = r.get("first_fail") or (0, "")
            inp = repr(task["inputs"][i])[:300]
            exp = repr(task["expected"][i])[:300]
            test_msg = f"A test failed. Input arguments: {inp}. Expected return value: {exp}. Error: {err}"
    return bool(r.get("passed")) and not violated, violated, test_msg


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-5-mini")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default=str(RESULTS / "feasibility.jsonl"))
    a = ap.parse_args()
    load_env()
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"], base_url="https://api.openai.com/v1", timeout=900)
    tasks = pickle.loads(TASKS_PKL.read_bytes())
    done = {r["task_id"] for r in read_jsonl(a.out) if r.get("feasible")}
    todo = [t for t in tasks if t["task_id"] not in done]
    print(f"{len(done)} tasks already shown feasible, {len(todo)} to try with {a.model}/{a.effort}", flush=True)
    system = system_prompt(RULE_IDS, "en")

    def run(task):
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user_prompt(task)}]
        history, ok, code = [], False, None
        for attempt in range(a.rounds + 1):
            try:
                resp = client.chat.completions.create(model=a.model, messages=msgs, reasoning_effort=a.effort,
                                                      max_completion_tokens=16000)
            except Exception as e:  # noqa: BLE001
                history.append({"attempt": attempt, "api_error": repr(e)[:200]})
                continue
            text = resp.choices[0].message.content or ""
            code, _ = extract_code(text)
            ok, violated, test_msg = evaluate(code, task)
            history.append({"attempt": attempt, "violated": violated, "test": test_msg})
            if ok:
                break
            fb = []
            if violated:
                fb.append("Your module violates these project rules:\n" + "\n".join(f"- {RULE[k]['en']}" for k in violated))
            if test_msg:
                fb.append(test_msg)
            msgs += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "\n\n".join(fb) + "\n\nFix the module so that it follows every project "
                      "rule and solves the task. Reply with the complete module in a single ```python code block."}]
        rec = {"task_id": task["task_id"], "model": f"{a.model}/{a.effort}", "feasible": ok, "attempts": len(history),
               "history": history, "witness": code if ok else None}
        with _lock:
            append_jsonl(a.out, rec)
            print(f"{task['task_id']:10s} feasible={ok} attempts={len(history)} "
                  f"last_violated={history[-1].get('violated')}", flush=True)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(run, todo))
    rows = {r["task_id"]: r for r in read_jsonl(a.out)}
    print(f"FEASIBLE: {sum(r['feasible'] for r in rows.values())}/{len(tasks)}", flush=True)


if __name__ == "__main__":
    main()
