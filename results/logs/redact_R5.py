"""Remove the account identifier that Claude Code injected into R5 outputs (module docstrings 'Author: ...').

Replacements keep the exact length (line-length rules are unaffected); every changed record is re-scored and
must give the same verdicts as before. The identifier is read from the environment, so it is not stored here:
    REDACT_USER=<account name> REDACT_EMAIL=<account email> python results/logs/redact_R5.py
(run from the repository root; the R5 files in this repository are already redacted).
"""
import hashlib, json, os, sys
sys.path.insert(0, "src")
from common import all_trials, load_tasks
from score import score_one, extract_code

USER, EMAIL = os.environ["REDACT_USER"], os.environ["REDACT_EMAIL"]


def same_length(stub, n):
    return (stub * (n // len(stub) + 1))[:n]


SUBS = [(EMAIL, same_length("author@example.org", len(EMAIL))), (USER, same_length("redacted", len(USER)))]
assert all(len(a) == len(b) for a, b in SUBS)

raw = [json.loads(l) for l in open("results/raw_R5.jsonl", encoding="utf-8")]
scored = {json.loads(l)["trial_id"]: json.loads(l) for l in open("results/scored_R5.jsonl", encoding="utf-8")}
trials = {t["trial_id"]: t for t in all_trials()}
tasks = {t["task_id"]: t for t in load_tasks()}
changed, diff = 0, []
for r in raw:
    t = r["text"]
    for a, b in SUBS:
        t = t.replace(a, b)
    if t == r["text"]:
        continue
    changed += 1
    r["text"] = t
    old = scored[r["trial_id"]]
    tr = trials[r["trial_id"]]
    new = score_one(r, tr, tasks[tr["task_id"]], limit=old.get("time_limit", 60.0))
    keys = [k for k in old if k not in ("code_sha", "time_limit", "m8_fixed", "serial_recheck")]
    new = json.loads(json.dumps(new))  # tuples -> lists, as stored
    bad = [k for k in keys if k in new and new[k] != old[k]]
    if bad:
        diff.append((r["trial_id"], bad))
    old["code_sha"] = hashlib.sha256(extract_code(t)[0].encode()).hexdigest()[:16]
print("changed", changed, "records; differing verdicts:", diff)
if diff:
    sys.exit("not written: verdicts differ")
with open("results/raw_R5.jsonl", "w", encoding="utf-8") as f:
    f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in raw)
with open("results/scored_R5.jsonl", "w", encoding="utf-8") as f:
    f.writelines(json.dumps(s, ensure_ascii=False) + "\n" for s in scored.values())
print("written")
