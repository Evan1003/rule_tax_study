"""Stage 4 of the follow-up (docs/followup_design.md, section 4): intervention (LH), dose (LD),
generalization (LG) and replication over time (LR). Block L (stage 3) is reused unchanged.

  python src/design_stage4.py   -> appends LH, LD, LG, LR to data/trials_followup.jsonl,
                                    writes results/followup/stage4_design.json
Deterministic: every random choice comes from rng_for(...) (sha256-derived seeds).
"""

from __future__ import annotations

import json
import pickle

import pandas as pd

from common import RESULTS, TASKS_PKL
from design import rng_for
from design_followup import existing, write
from design_load import dependent
from prompts import rule_text
from rules import RULE_IDS

OUT = RESULTS / "followup"
NEW = ("LH", "LD", "LG", "LR")
DOSE_TARGETS = ("M2", "M4")
DOSE_K = (0, 4, 8, 25)
GEN_PAIRS = [("M3", "S6"), ("M3", "S5"), ("M8", "S12"), ("M8", "S3"), ("M4", "M2"), ("M8", "S4"), ("S6", "M4"),
             ("S2", "M7"), ("M3", "M9"), ("M7", "M15"), ("S2", "S9"), ("M2", "M3"), ("S5", "S2")]


def hint(ind: str, j: str) -> str:
    return f'Note: these rules interact. When you follow "{rule_text(ind, "en")}", still follow "{rule_text(j, "en")}".'


GENERIC = "Note: these rules interact. Before replying, check that your code follows every rule in this list."


def trial(tid, block, t, rules, **kw):
    return {"trial_id": tid, "block": block, "task_id": t, "n": len(rules), "comp": "load", "rules": rules,
            "lang": "en", "pair": None, "channel": "system", "rep": 1, **kw}


def bg_pool(j, ih, i0, col):
    """Same algorithm as design_load: rules with |V(b->j)| <= 0.02, else the 13 smallest |V|."""
    pool = [b for b in RULE_IDS if b not in (j, ih, i0) and not dependent(b, j) and not dependent(j, b)
            and not dependent(b, ih) and not dependent(b, i0)]
    ok = [b for b in pool if abs(col.get(b, 0.0)) <= 0.02]
    if len(ok) < 13:
        ok = sorted(pool, key=lambda b: abs(col.get(b, 0.0)))[:13]
    return pool, ok


def main() -> None:
    V = pd.read_csv(OUT / "V_R1.csv", index_col=0)
    load = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    trials = [t for t in existing() if t["block"] not in NEW]
    L = {t["trial_id"]: t for t in trials if t["block"] == "L"}
    col_of = lambda j: {i: float(V.loc[i, j]) for i in RULE_IDS if i != j and not dependent(i, j)}
    info = {"hint_template": hint("M3", "M2"), "generic": GENERIC, "dose": [], "generalization": []}

    # LH: intervention on the stage-3 high arm (same rules, same order) + one note line
    for d in load:
        j, ih = d["target"], d["high"]
        for t in tasks:
            base = L[f"L|{t}|{j}|high"]
            for arm, extra in (("hint", hint(ih, j)), ("generic", GENERIC)):
                trials.append(trial(f"LH|{t}|{j}|{arm}", "LH", t, list(base["rules"]), extra=[extra],
                                    target=j, inducer=ih, arm=arm))

    # LD: dose response for M2 and M4, nested backgrounds built from the stage-3 sample order
    for d in load:
        j, ih, i0 = d["target"], d["high"], d["neutral"]
        if j not in DOSE_TARGETS:
            continue
        col = col_of(j)
        pool, ok = bg_pool(j, ih, i0, col)
        assert sorted(ok) == sorted(d["background_pool"]), j
        for t in tasks:
            bg13 = rng_for("L", t, j).sample(ok, 13)
            assert set(bg13) | {ih, j} == set(L[f"L|{t}|{j}|high"]["rules"]), (t, j)
            rest = sorted(b for b in pool if b not in bg13)
            bg25 = bg13 + rng_for("LD", t, j).sample(rest, 12)
            for k in DOSE_K:
                bg = bg13[:k] if k <= 13 else bg25
                for arm, ind in (("high", ih), ("neutral", i0)):
                    rules = bg + [ind, j]
                    rng_for("LD", t, j, k, arm).shuffle(rules)
                    trials.append(trial(f"LD|{t}|{j}|k{k}|{arm}", "LD", t, rules, target=j, inducer=ind, arm=arm, k=k))
        info["dose"].append({"target": j, "high": ih, "neutral": i0, "k": list(DOSE_K), "extra_pool": len(pool)})

    # LG: new (inducer, target) pairs, same algorithm as stage 3 with a new seed key
    for ih, j in GEN_PAIRS:
        col = col_of(j)
        old = next((d for d in load if d["target"] == j), None)
        excl = {ih} | ({old["high"], old["neutral"]} if old else set())
        neutral = sorted(i for i, v in col.items() if abs(v) <= 0.02 and i not in excl)
        # stage-3 fallback: if no |V| <= 0.02 rule is left, take the smallest |V|
        i0 = (rng_for("LG", ih, j).choice(neutral) if neutral
              else min((i for i in col if i not in excl), key=lambda i: abs(col[i])))
        pool, ok = bg_pool(j, ih, i0, col)
        for t in tasks:
            bg = rng_for("LG", t, ih, j).sample(ok, 13)
            for arm, ind in (("high", ih), ("neutral", i0)):
                rules = bg + [ind, j]
                rng_for("LG", t, ih, j, arm).shuffle(rules)
                trials.append(trial(f"LG|{t}|{ih}>{j}|{arm}", "LG", t, rules, target=j, inducer=ind, arm=arm))
        info["generalization"].append({"target": j, "high": ih, "V_high": round(col[ih], 4), "neutral": i0,
                                       "V_neutral": round(col[i0], 4), "background_pool": ok})

    # LR: exact copy of block L, re-called on a later date
    for tid, tr in L.items():
        trials.append({**tr, "trial_id": "LR" + tid[1:], "block": "LR", "rep": 2})

    write(trials)
    (OUT / "stage4_design.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    for b in NEW:
        print(b, sum(t["block"] == b for t in trials))
    for g in info["generalization"]:
        print(f"  LG {g['high']:>4s}->{g['target']:<4s} V={g['V_high']:+.2f}  neutral {g['neutral']} V={g['V_neutral']:+.2f}  pool {len(g['background_pool'])}")


if __name__ == "__main__":
    main()
