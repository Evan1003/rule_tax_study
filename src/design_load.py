"""Stage 3 of the follow-up (block L): displacement under load (docs/followup_design.md, stage 3).

  python src/design_load.py   -> appends block L to data/trials_followup.jsonl,
                                  writes results/followup/load_design.json
"""

from __future__ import annotations

import json
import pickle
import random

import pandas as pd

from common import RESULTS, TASKS_PKL
from design import rng_for
from design_followup import existing, write
from rules import RULE_IDS

EXCLUDE = {("S2", "S14"), ("S14", "S2"), ("S3", "S4"), ("S4", "S3")}


def dependent(a: str, b: str) -> bool:
    return (a, b) in EXCLUDE


def main() -> None:
    V = pd.read_csv(RESULTS / "followup" / "V_R1.csv", index_col=0)
    c = json.loads((RESULTS / "followup" / "predictions.json").read_text(encoding="utf-8"))["alone_compliance"]
    targets = []
    for j in RULE_IDS:
        if c[j] < 0.80:
            continue
        col = {i: V.loc[i, j] for i in RULE_IDS if i != j and not dependent(i, j)}
        ih = max(col, key=col.get)
        if col[ih] >= 0.20:
            targets.append((col[ih], j, ih, col))
    targets = sorted(targets, key=lambda x: -x[0])[:8]
    rng = random.Random(42)
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    trials = [t for t in existing() if t["block"] != "L"]
    design = []
    for vmax, j, ih, col in targets:
        neutral = sorted(i for i, v in col.items() if abs(v) <= 0.02 and i != ih)
        i0 = rng.choice(neutral) if neutral else min((i for i in col if i != ih), key=lambda i: abs(col[i]))
        pool = [b for b in RULE_IDS if b not in (j, ih, i0) and not dependent(b, j) and not dependent(j, b)
                and not dependent(b, ih) and not dependent(b, i0)]
        ok = [b for b in pool if abs(col.get(b, 0.0)) <= 0.02]
        if len(ok) < 13:
            ok = sorted(pool, key=lambda b: abs(col.get(b, 0.0)))[:13]
        design.append({"target": j, "high": ih, "V_high": round(float(vmax), 4), "neutral": i0,
                       "V_neutral": round(float(col[i0]), 4), "background_pool": ok})
        for t in tasks:
            bg = rng_for("L", t, j).sample(ok, 13)
            for arm, ind in (("high", ih), ("neutral", i0)):
                rules = bg + [ind, j]
                rng_for("L", t, j, arm).shuffle(rules)
                trials.append({"trial_id": f"L|{t}|{j}|{arm}", "block": "L", "task_id": t, "n": 15, "comp": "load",
                               "rules": rules, "lang": "en", "pair": None, "channel": "system", "rep": 1,
                               "target": j, "inducer": ind, "arm": arm})
    write(trials)
    (RESULTS / "followup" / "load_design.json").write_text(json.dumps(design, indent=1), encoding="utf-8")
    for d in design:
        print(f"target {d['target']:4s} high {d['high']:4s} (V={d['V_high']:+.2f})  neutral {d['neutral']:4s} "
              f"(V={d['V_neutral']:+.2f})  background pool {len(d['background_pool'])}")
    print(sum(t["block"] == "L" for t in trials), "trials")


if __name__ == "__main__":
    main()
