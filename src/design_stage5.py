"""Stage 5 of the follow-up (docs/followup_design.md, stage 5): mechanisms and remedies, regime R1.

  python src/design_stage5.py   -> appends LF, LS, RV, LX to data/trials_followup.jsonl,
                                    writes results/followup/stage5_design.json
LF  positive vs negative wording of 7 prohibition rules (alone / load / displacement)
LS  rewriting the habit source (S5, S6) so that it no longer invites `typing`
RV  second round: self-check vs rule-checker feedback (needs scored R1 first-round outputs)
LX  stage-3 design with 13 irrelevant background rules
Deterministic: every random choice comes from rng_for(...) (sha256-derived seeds).
"""

from __future__ import annotations

import json
import pickle

from common import RESULTS, TASKS_PKL, TRIALS_JSONL, read_jsonl
from design import rng_for
from design_followup import existing, write
from design_load import dependent
from rules import IRR_IDS, RULE, RULE_IDS

OUT = RESULTS / "followup"
NEW = ("LF", "LS", "RV", "LX")
DYN = {"M6", "M7", "M11"}

POSITIVE = {
    "M2": "Write every loop as a `for` loop.",
    "M3": "Build every list, dict, set or sequence with explicit `for` loop statements.",
    "M4": "The module must be self-contained: use only built-in functions and types.",
    "M5": "Define every function with `def`.",
    "M12": "When items must be ordered, implement the ordering yourself with loops.",
    "M13": "When you need indices while iterating, use `enumerate`.",
    "M15": "Handle every error and edge case with explicit `if` checks only.",
}
SOURCE = {
    "S5": "Every function parameter must have a type annotation written with built-in types such as "
          "`int`, `list[int]` or `dict[str, int]`.",
    "S6": "Every function must have a return type annotation written with built-in types such as "
          "`int`, `list[int]` or `dict[str, int]`.",
}
SELF = ("Check your module against every project rule above and fix any violation. "
        "Reply with the complete module in a single ```python code block.")
TOOL_HEAD = "The project's rule checker reported these violations:"
TOOL_TAIL = "Fix them and reply with the complete module in a single ```python code block."


def main() -> None:
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    trials = [t for t in existing() if t["block"] not in NEW]
    by_id = {t["trial_id"]: t for t in read_jsonl(TRIALS_JSONL) + trials}  # main design + follow-up
    load = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    base = {"block": None, "n": None, "comp": "load", "lang": "en", "pair": None, "channel": "system", "rep": 1}

    # ---- LF: wording
    for j in POSITIVE:
        for t in tasks:
            trials.append({**base, "trial_id": f"LF|{t}|{j}|alone|pos", "block": "LF", "task_id": t, "n": 1,
                           "rules": [j], "variant": {j: POSITIVE[j]}, "target": j, "context": "alone", "wording": "pos"})
            others = [r for r in RULE_IDS if r != j and not dependent(r, j) and not dependent(j, r)]
            rules = rng_for("LF", t, j).sample(others, 14) + [j]
            rng_for("LF", t, j, "order").shuffle(rules)
            for w in ("neg", "pos"):
                trials.append({**base, "trial_id": f"LF|{t}|{j}|load|{w}", "block": "LF", "task_id": t, "n": 15,
                               "rules": list(rules), "variant": {j: POSITIVE[j]} if w == "pos" else {},
                               "target": j, "context": "load", "wording": w})
    for j in ("M2", "M4"):
        for t in tasks:
            src = by_id[f"L|{t}|{j}|high"]
            trials.append({**src, "trial_id": f"LF|{t}|{j}|disp|pos", "block": "LF", "variant": {j: POSITIVE[j]},
                           "context": "disp", "wording": "pos"})

    # ---- LS: rewrite the habit source
    for src_id, ind in ((lambda t: f"L|{t}|M4|high", "S5"), (lambda t: f"LG|{t}|S6>M4|high", "S6")):
        for t in tasks:
            src = by_id[src_id(t)]
            assert ind in src["rules"] and "M4" in src["rules"]
            trials.append({**src, "trial_id": f"LS|{t}|{ind}>M4|rewrite", "block": "LS",
                           "variant": {ind: SOURCE[ind]}, "source": src["trial_id"]})

    # ---- RV: second round on stored R1 first-round outputs
    scored = {r["trial_id"]: r for r in read_jsonl(RESULTS / "scored_R1.jsonl")}
    bases = [tid for tid in by_id if tid.startswith("L|")] + \
            [tid for tid, t in by_id.items() if t["block"] == "D"] + \
            [tid for tid, t in by_id.items() if t["block"] == "C" and t["n"] == 15 and t["comp"] == "mix"]
    n_tool = 0
    for tid in bases:
        b, s = by_id[tid], scored[tid]
        common = {k: v for k, v in b.items() if k not in ("trial_id", "block")}
        trials.append({**common, "trial_id": f"RV|{tid}|self", "block": "RV",
                       "followup": {"base": tid, "kind": "self", "message": SELF}})
        bad = [k for k in s["rules"] if not s["comply_all30"][k] and not (k in DYN and not s["dyn_determinable"])]
        if bad:
            msg = TOOL_HEAD + "\n" + "\n".join(f"- {RULE[k]['en']}" for k in bad) + "\n" + TOOL_TAIL
            trials.append({**common, "trial_id": f"RV|{tid}|tool", "block": "RV",
                           "followup": {"base": tid, "kind": "tool", "message": msg, "violated": bad}})
            n_tool += 1

    # ---- LX: irrelevant background
    for d in load:
        j = d["target"]
        for t in tasks:
            bg = rng_for("LX", t, j).sample(IRR_IDS, 13)
            for arm, ind in (("high", d["high"]), ("neutral", d["neutral"])):
                rules = bg + [ind, j]
                rng_for("LX", t, j, arm).shuffle(rules)
                trials.append({**base, "trial_id": f"LX|{t}|{j}|{arm}", "block": "LX", "task_id": t, "n": 15,
                               "rules": rules, "target": j, "inducer": ind, "arm": arm})

    write(trials)
    info = {"positive": POSITIVE, "source_rewrites": SOURCE, "self_message": SELF,
            "tool_format": [TOOL_HEAD, "- <rule text> (one per violated rule)", TOOL_TAIL],
            "rv_bases": len(bases), "rv_tool_calls": n_tool}
    (OUT / "stage5_design.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    for b in NEW:
        print(b, sum(t["block"] == b for t in trials))
    print(f"RV: {len(bases)} first-round outputs, {n_tool} with violations get tool feedback")


if __name__ == "__main__":
    main()
