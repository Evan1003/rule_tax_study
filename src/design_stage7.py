"""Stage 7 (docs/followup_design.md, stage 7): causal test of word priming, Qwen repair, dose curve points.

  python src/design_stage7.py   -> appends LW, RQ, LD2 to data/trials_followup.jsonl,
                                    writes results/followup/stage7_design.json
LW   M4 / M15 in three wordings (neg, trig, clean) that differ only by the trigger words     (R1)
RQ   second round (self / tool) on R3's own first-round outputs, same messages as RV        (R3)
LD2  dose design of block LD at k = 2, 6, 10                                                 (R1)
"""

from __future__ import annotations

import json
import pickle

import pandas as pd

from common import RESULTS, TASKS_PKL, TRIALS_JSONL, read_jsonl
from design import rng_for
from design_followup import existing, write
from design_load import dependent
from design_stage4 import DOSE_TARGETS, bg_pool, trial
from design_stage5 import DYN, POSITIVE, SELF, TOOL_HEAD, TOOL_TAIL
from rules import RULE, RULE_IDS

OUT = RESULTS / "followup"
NEW = ("LW", "RQ", "LD2")
CLEAN = {
    "M4": "The module must be self-contained: use only built-in functions.",
    "M15": "Handle every edge case with explicit `if` checks only.",
}
WORDING = {j: {"neg": None, "trig": POSITIVE[j], "clean": CLEAN[j]} for j in CLEAN}
NEW_K = (2, 6, 10)


def main() -> None:
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    trials = [t for t in existing() if t["block"] not in NEW]
    by_id = {t["trial_id"]: t for t in read_jsonl(TRIALS_JSONL) + trials}
    assert WORDING["M4"]["trig"].replace(" and types", "") == CLEAN["M4"]
    assert WORDING["M15"]["trig"].replace("error and ", "") == CLEAN["M15"]

    # ---- LW: word priming, fresh calls for all three wordings
    contexts = {"M4": {"load": lambda t: by_id[f"LF|{t}|M4|load|neg"]["rules"],
                       "disp": lambda t: by_id[f"L|{t}|M4|high"]["rules"]},
                "M15": {"alone": lambda t: ["M15"],
                        "load": lambda t: by_id[f"LF|{t}|M15|load|neg"]["rules"]}}
    for j, ctxs in contexts.items():
        for ctx, rules_of in ctxs.items():
            for t in tasks:
                rules = list(rules_of(t))
                assert j in rules
                for w, text in WORDING[j].items():
                    trials.append(trial(f"LW|{t}|{j}|{ctx}|{w}", "LW", t, rules,
                                        variant={j: text} if text else {}, target=j, context=ctx, wording=w, rep=7))

    # ---- RQ: second round on R3's first-round outputs
    scored = {r["trial_id"]: r for r in read_jsonl(RESULTS / "scored_R3.jsonl")}
    bases = [tid for tid in by_id if tid.startswith("L|")] + \
            [tid for tid, t in by_id.items() if t["block"] == "D"] + \
            [tid for tid, t in by_id.items() if t["block"] == "C" and t["n"] == 15 and t["comp"] == "mix"]
    n_tool = 0
    for tid in bases:
        b, s = by_id[tid], scored[tid]
        common = {k: v for k, v in b.items() if k not in ("trial_id", "block")}
        trials.append({**common, "trial_id": f"RQ|{tid}|self", "block": "RQ",
                       "followup": {"base": tid, "kind": "self", "message": SELF}})
        bad = [k for k in s["rules"] if not s["comply_all30"][k] and not (k in DYN and not s["dyn_determinable"])]
        if bad:
            msg = TOOL_HEAD + "\n" + "\n".join(f"- {RULE[k]['en']}" for k in bad) + "\n" + TOOL_TAIL
            trials.append({**common, "trial_id": f"RQ|{tid}|tool", "block": "RQ",
                           "followup": {"base": tid, "kind": "tool", "message": msg, "violated": bad}})
            n_tool += 1

    # ---- LD2: dose points k = 2, 6, 10 (same nesting as block LD)
    V = pd.read_csv(OUT / "V_R1.csv", index_col=0)
    load = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    for d in load:
        j, ih, i0 = d["target"], d["high"], d["neutral"]
        if j not in DOSE_TARGETS:
            continue
        col = {i: float(V.loc[i, j]) for i in RULE_IDS if i != j and not dependent(i, j)}
        _, ok = bg_pool(j, ih, i0, col)
        for t in tasks:
            bg13 = rng_for("L", t, j).sample(ok, 13)
            assert set(bg13[:8]) | {ih, j} == set(by_id[f"LD|{t}|{j}|k8|high"]["rules"]), (t, j)
            for k in NEW_K:
                for arm, ind in (("high", ih), ("neutral", i0)):
                    rules = bg13[:k] + [ind, j]
                    rng_for("LD", t, j, k, arm).shuffle(rules)
                    trials.append(trial(f"LD2|{t}|{j}|k{k}|{arm}", "LD2", t, rules, target=j, inducer=ind, arm=arm, k=k))

    write(trials)
    info = {"wording": WORDING, "rq_bases": len(bases), "rq_tool_calls": n_tool, "dose_k_new": list(NEW_K)}
    (OUT / "stage7_design.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    for b in NEW:
        print(b, sum(t["block"] == b for t in trials))
    print(f"RQ: {len(bases)} first-round outputs, {n_tool} with violations get tool feedback")


if __name__ == "__main__":
    main()
