"""Follow-up experiment: constraint displacement as a *predictable* phenomenon (docs/followup_design.md).

Stage 1 (block U): every rule alone on all 100 tasks -> induced-violation matrix
    V[i][j] = P(violate j | only rule i asked) - P(violate j | no rules)
Stage 2 (block P): rule pairs (i, j) chosen from V *before* they are run; each pair asked together on
    all 100 tasks. Displacement effect = comply_j(j alone, from U) - comply_j(i and j together).

  python src/design_followup.py stage1
  python src/design_followup.py stage2 --pairs results/followup/predictions.json
Writes data/trials_followup.jsonl (appends stage 2 to stage 1; ids never change).
"""

from __future__ import annotations

import argparse
import json
import pickle

from common import DATA, TASKS_PKL
from design import rng_for
from rules import RULE_IDS

FOLLOWUP = DATA / "trials_followup.jsonl"


def write(trials: list[dict]) -> None:
    tmp = FOLLOWUP.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for tr in trials:
            f.write(json.dumps(tr) + "\n")
    tmp.replace(FOLLOWUP)


def existing() -> list[dict]:
    if not FOLLOWUP.exists():
        return []
    return [json.loads(l) for l in FOLLOWUP.read_text(encoding="utf-8").splitlines() if l.strip()]


def stage1() -> None:
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    trials = [t for t in existing() if t["block"] != "U"]
    for r in RULE_IDS:
        for t in tasks:
            trials.append({"trial_id": f"U|{t}|{r}", "block": "U", "task_id": t, "n": 1, "comp": r[0],
                           "rules": [r], "lang": "en", "pair": None, "channel": "system", "rep": 1})
    write(trials)
    print(f"stage 1: {sum(t['block'] == 'U' for t in trials)} trials")


def stage2(pairs_file: str) -> None:
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    pairs = json.loads(open(pairs_file, encoding="utf-8").read())["pairs"]
    trials = [t for t in existing() if t["block"] != "P"]
    for p in pairs:
        i, j = p["i"], p["j"]
        for t in tasks:
            rules = [i, j]
            rng_for("P", t, i, j).shuffle(rules)
            trials.append({"trial_id": f"P|{t}|{i}+{j}", "block": "P", "task_id": t, "n": 2, "comp": "pair",
                           "rules": rules, "lang": "en", "pair": f"U|{t}|{j}", "channel": "system", "rep": 1,
                           "target": j, "inducer": i})
    write(trials)
    print(f"stage 2: {sum(t['block'] == 'P' for t in trials)} trials for {len(pairs)} pairs")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["stage1", "stage2"])
    ap.add_argument("--pairs")
    a = ap.parse_args()
    stage1() if a.stage == "stage1" else stage2(a.pairs)
