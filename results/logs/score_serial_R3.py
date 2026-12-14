"""Serial scoring of the R3 records that time out under parallel scoring (same as score.py's serial recheck)."""
import json, sys, time
sys.path.insert(0, "src")
from common import RESULTS, all_trials, load_tasks, read_jsonl, append_jsonl
from timing import TIMES, limit_for
import score
out = RESULTS / "scored_R3.jsonl"
raw = [r for r in read_jsonl(RESULTS / "raw_R3.jsonl") if not r.get("error")]
done = {r["trial_id"] for r in read_jsonl(out)}
pend = [r for r in raw if r["trial_id"] not in done]
trials = {t["trial_id"]: t for t in all_trials()}; tasks = {t["task_id"]: t for t in load_tasks()}
times = json.loads(TIMES.read_text(encoding="utf-8"))
print(len(pend), "pending", flush=True)
for rec in pend:
    tr = trials[rec["trial_id"]]; t0 = time.time()
    s = score.score_one(rec, tr, tasks[tr["task_id"]], limit_for(tr["task_id"], times))
    s["serial_recheck"] = True
    append_jsonl(out, s)
    print(rec["trial_id"], "timeout" if s["timeout"] else "ok", round(time.time() - t0), flush=True)
