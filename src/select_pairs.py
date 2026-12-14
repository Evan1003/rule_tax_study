"""Stage-1 analysis of the follow-up: induced-violation matrix V and the pre-registered pair selection
(docs/followup_design.md). Deterministic; run once after stage 1 is scored.

  python src/select_pairs.py --regime R1   -> results/followup/V_R1.csv, results/followup/predictions.json
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
import pandas as pd

from common import RESULTS, read_jsonl
from rules import RULE_IDS

DYN = {"M6", "M7", "M11"}
EXCLUDE = {("S2", "S14"), ("S14", "S2"), ("S3", "S4"), ("S4", "S3")}
OUT = RESULTS / "followup"


def violated(r: dict, j: str):
    """1/0 violation of rule j in a scored trial, or None if undeterminable (dynamic rule, module did not load)."""
    if j in DYN and not r.get("dyn_determinable", r.get("load_ok")):
        return None
    return 0 if r["comply_all30"][j] else 1


def rate(rows: list[dict], j: str) -> tuple[float, int]:
    v = [x for x in (violated(r, j) for r in rows) if x is not None]
    return (float(np.mean(v)) if v else float("nan")), len(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regime", default="R1")
    a = ap.parse_args()
    rows = read_jsonl(RESULTS / f"scored_{a.regime}.jsonl")
    base = [r for r in rows if r["block"] == "A" or (r["block"] == "H" and r["n"] == 0)]
    U = {i: [r for r in rows if r["block"] == "U" and r["rules"] == [i]] for i in RULE_IDS}
    assert len(base) == 200 and all(len(U[i]) == 100 for i in RULE_IDS), (len(base), {i: len(U[i]) for i in RULE_IDS})
    b = {j: rate(base, j)[0] for j in RULE_IDS}
    c = {j: 1 - rate(U[j], j)[0] for j in RULE_IDS}  # compliance with j when asked alone
    V = pd.DataFrame(index=RULE_IDS, columns=RULE_IDS, dtype=float)
    for i in RULE_IDS:
        for j in RULE_IDS:
            if i != j:
                V.loc[i, j] = rate(U[i], j)[0] - b[j]
    OUT.mkdir(parents=True, exist_ok=True)
    V.round(4).to_csv(OUT / f"V_{a.regime}.csv")

    # ---- pre-registered selection
    cand = [(i, j, V.loc[i, j]) for i in RULE_IDS for j in RULE_IDS
            if i != j and (i, j) not in EXCLUDE and c[j] >= 0.80 and not np.isnan(V.loc[i, j])]
    pred, per_j, per_i = [], {}, {}
    for i, j, v in sorted(cand, key=lambda x: -x[2]):
        if v < 0.05 or len(pred) == 10:
            break
        if per_j.get(j, 0) < 2 and per_i.get(i, 0) < 2:
            pred.append({"i": i, "j": j, "V": round(float(v), 4), "group": "predicted"})
            per_j[j] = per_j.get(j, 0) + 1
            per_i[i] = per_i.get(i, 0) + 1
    rng = random.Random(42)
    used = {(p["i"], p["j"]) for p in pred}
    ctrl = []
    for p in pred:
        j = p["j"]
        pool = [(i, v) for i, jj, v in cand if jj == j and abs(v) <= 0.02 and (i, j) not in used]
        if pool:
            i, v = rng.choice(sorted(pool))
        else:
            i, v = min(((i, v) for i, jj, v in cand if jj == j and (i, j) not in used), key=lambda x: abs(x[1]))
        used.add((i, j))
        ctrl.append({"i": i, "j": j, "V": round(float(v), 4), "group": "control", "matched_to": p["i"]})
    out = {"regime": a.regime, "baseline_violation": {k: round(v, 4) for k, v in b.items()},
           "alone_compliance": {k: round(v, 4) for k, v in c.items()}, "pairs": pred + ctrl}
    (OUT / "predictions.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{len(cand)} eligible pairs; V>=0.05: {sum(v >= 0.05 for *_, v in cand)}")
    for p in pred + ctrl:
        print(f"  {p['group']:9s} {p['i']:>4s} -> {p['j']:<4s} V={p['V']:+.3f}   (c_j={c[p['j']]:.2f}, b_j={b[p['j']]:.2f})")
    top = V.stack().sort_values(ascending=False).head(12)
    print("largest V overall:", ", ".join(f"{i}->{j} {v:+.2f}" for (i, j), v in top.items()))


if __name__ == "__main__":
    main()
