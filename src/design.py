"""Generate the full, regime-independent trial list (docs/research_design.md, 5.2).

  python src/design.py      -> data/trials.jsonl

Every trial fixes: task, block, number of rules n, composition (S / M / mix), the ordered rule
list (random order => position effects come for free) and the rule language. Randomness is
derived from a per-trial seed so the file is byte-identical on every run.

Blocks
  A  n=0 baseline                                    100
  B  each rule alone on 30 random tasks              900
  C  n in {2,4,8,15} x {S, M, mix} x 100 tasks       1200
  D  n=30 (all rules) x 100 tasks                    100
  E  Traditional Chinese rule text, paired with the English A, C-mix-8 and D trials   300
Added 2026-12-05 after the validity review (docs/research_design.md, change log):
  F  irrelevant-rule control: n in {15, 30} rules about other parts of the repo        200
  G  channel control: the C-mix-8 and D rule lists placed in the first *user* message  200
  H  repeatability: exact repeats of the A and D trials (noise floor)                  200
Regime coverage: R1/R3 run A-H; R2 runs A-D and F-H; R4 (Qwen thinking) runs A, C-mix-{4,15}, D;
R5 (Claude Sonnet, subscription quota) runs A, C-mix, D, F.
"""

from __future__ import annotations

import hashlib
import json
import pickle
import random

from common import DATA, SEED, TASKS_PKL, TRIALS_JSONL
from rules import IRR_IDS, M_IDS, RULE_IDS, S_IDS

NS = [2, 4, 8, 15]


def rng_for(*key) -> random.Random:
    h = hashlib.sha256(("|".join(map(str, (SEED,) + key))).encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def main() -> None:
    tasks = [t["task_id"] for t in pickle.loads(TASKS_PKL.read_bytes())]
    trials = []

    def add(block, task, n, comp, rules, lang="en", pair=None, channel="system", rep=1):
        tid = f"{block}|{task}|n{n}|{comp}|{lang}" + (f"|{rules[0]}" if block == "B" else "")
        if channel != "system":
            tid += f"|{channel}"
        if rep != 1:
            tid += f"|rep{rep}"
        trials.append({"trial_id": tid, "block": block, "task_id": task, "n": n, "comp": comp,
                       "rules": rules, "lang": lang, "pair": pair, "channel": channel, "rep": rep})

    for t in tasks:
        add("A", t, 0, "none", [])
    for r in RULE_IDS:
        for t in sorted(rng_for("B", r).sample(tasks, 30), key=tasks.index):
            add("B", t, 1, "S" if r in S_IDS else "M", [r])
    for t in tasks:
        for n in NS:
            for comp in ("S", "M", "mix"):
                rg = rng_for("C", t, n, comp)
                if comp == "S":
                    rules = rg.sample(S_IDS, n)
                elif comp == "M":
                    rules = rg.sample(M_IDS, n)
                else:
                    ns = n // 2 + (rg.random() < 0.5 if n % 2 else 0)
                    rules = rg.sample(S_IDS, ns) + rg.sample(M_IDS, n - ns)
                rg.shuffle(rules)
                add("C", t, n, comp, rules)
    for t in tasks:
        rules = RULE_IDS[:]
        rng_for("D", t).shuffle(rules)
        add("D", t, 30, "mix", rules)
    # E: same rules and order as the paired English trial, rule text in Traditional Chinese
    en = {tr["trial_id"]: tr for tr in trials}
    for t in tasks:
        for src in (f"A|{t}|n0|none|en", f"C|{t}|n8|mix|en", f"D|{t}|n30|mix|en"):
            s = en[src]
            add("E", t, s["n"], s["comp"], s["rules"], lang="zh", pair=src)
    # F: irrelevant-rule control (same n as the largest relevant conditions)
    for t in tasks:
        for n in (15, 30):
            add("F", t, n, "irr", rng_for("F", t, n).sample(IRR_IDS, n))
    # G: channel control, identical rule lists placed in the first user message
    for t in tasks:
        for src in (f"C|{t}|n8|mix|en", f"D|{t}|n30|mix|en"):
            s = en[src]
            add("G", t, s["n"], s["comp"], s["rules"], pair=src, channel="user")
    # H: exact repeats (noise floor)
    for t in tasks:
        for src in (f"A|{t}|n0|none|en", f"D|{t}|n30|mix|en"):
            s = en[src]
            add("H", t, s["n"], s["comp"], s["rules"], pair=src, rep=2)

    DATA.mkdir(exist_ok=True)
    tmp = TRIALS_JSONL.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for tr in trials:
            f.write(json.dumps(tr) + "\n")
    tmp.replace(TRIALS_JSONL)  # atomic: running jobs never see a half-written file
    from collections import Counter
    print(len(trials), dict(Counter(tr["block"] for tr in trials)))


# which trials each regime runs
def in_regime(tr: dict, regime: str) -> bool:
    b = tr["block"]
    if regime in ("R1", "R3"):
        return True
    if regime == "R2":
        return b != "E"  # A-D and F-H
    if regime == "R5":  # Claude Sonnet (subscription quota): core subset A, C-mix, D, F
        return b in ("A", "D", "F", "L") or (b == "C" and tr["comp"] == "mix")  # + L: stage-4 replication
    if regime == "R4":
        return b in ("A", "D") or (b == "C" and tr["comp"] == "mix" and tr["n"] in (4, 15))
    if regime == "R6":  # GPT-5-nano minimal, stage 6.3
        return b in ("A", "D", "L")
    raise ValueError(regime)


if __name__ == "__main__":
    main()
