"""Stage 6 (docs/followup_design.md, stage 6): power and generality.

  python src/design_stage6.py   -> appends LF2 and LE to data/trials_followup.jsonl
LF2  four more repeats of the stage-5.1 M2 load trials (both wordings)
LE   the stage-3 design on 100 HumanEval+ tasks (data/tasks_he.pkl); pairs and background pools from MBPP+ R1
(R6 = GPT-5-nano minimal runs the existing blocks A, D, L; no new trials needed.)
"""

from __future__ import annotations

import json
import pickle

from common import RESULTS, tasks_he_bytes
from design import rng_for
from design_followup import existing, write

NEW = ("LF2", "LE")


def main() -> None:
    trials = [t for t in existing() if t["block"] not in NEW]
    lf = [t for t in trials if t["block"] == "LF" and t.get("target") == "M2" and t.get("context") == "load"]
    assert len(lf) == 200
    for t in lf:
        for rep in (2, 3, 4, 5):
            trials.append({**t, "trial_id": f"LF2{t['trial_id'][2:]}|r{rep}", "block": "LF2", "rep": rep})
    load = json.loads((RESULTS / "followup" / "load_design.json").read_text(encoding="utf-8"))
    he = [t["task_id"] for t in pickle.loads(tasks_he_bytes())]
    for d in load:
        j = d["target"]
        for t in he:
            bg = rng_for("LE", t, j).sample(d["background_pool"], 13)
            for arm, ind in (("high", d["high"]), ("neutral", d["neutral"])):
                rules = bg + [ind, j]
                rng_for("LE", t, j, arm).shuffle(rules)
                trials.append({"trial_id": f"LE|{t}|{j}|{arm}", "block": "LE", "task_id": t, "n": 15, "comp": "load",
                               "rules": rules, "lang": "en", "pair": None, "channel": "system", "rep": 1,
                               "target": j, "inducer": ind, "arm": arm})
    write(trials)
    for b in NEW:
        print(b, sum(t["block"] == b for t in trials))


if __name__ == "__main__":
    main()
