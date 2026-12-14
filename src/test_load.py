"""Pre-registered test of stage 3 (block L): displacement under load (docs/followup_design.md, stage 3).

  python src/test_load.py   -> results/followup/tests_load.json (+ printout)

Primary T-L1: compliance with target j, paired by (task, target): high-pressure arm vs neutral arm.
Cochran-Mantel-Haenszel test stratified by target, one-sided (high arm lower). Holm over R1, R2.

Stage 4 reuses it: --regimes R3,R5 (T-X, Holm over R3, R5), --block LR (T-R, replication over time),
--parsable-only (sensitivity: drop pairs where either arm's code does not parse; those count as violating every rule).
"""

from __future__ import annotations

import argparse
import json

import numpy as np
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

from common import RESULTS, read_jsonl
from select_pairs import violated

OUT = RESULTS / "followup"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regimes", default="R1,R2")
    ap.add_argument("--block", default="L")
    ap.add_argument("--parsable-only", action="store_true")
    args = ap.parse_args()
    design = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    res, ps = {}, []
    for reg in args.regimes.split(","):
        rows = {r["trial_id"]: r for r in read_jsonl(RESULTS / f"scored_{reg}.jsonl") if r["block"] == args.block
                and (r["syntax_ok"] or not args.parsable_only)}
        tables, per = [], []
        for d in design:
            j = d["target"]
            hi, ne = [], []
            for tid, r in rows.items():
                if not tid.endswith(f"|{j}|high"):
                    continue
                r0 = rows.get(tid[: -len("high")] + "neutral")
                if r0 is None:
                    continue
                a, b = violated(r, j), violated(r0, j)
                if a is None or b is None:
                    continue
                hi.append(1 - a)
                ne.append(1 - b)
            if not hi:
                continue
            # 2x2 per stratum: rows = arm (high, neutral), cols = (comply, violate)
            t = np.array([[sum(hi), len(hi) - sum(hi)], [sum(ne), len(ne) - sum(ne)]], dtype=float)
            tables.append(t + 0.5)
            x = sum(1 for u, v in zip(hi, ne) if v and not u)  # complied only in neutral arm
            y = sum(1 for u, v in zip(hi, ne) if u and not v)
            per.append({"target": j, "high": d["high"], "neutral": d["neutral"], "V_high": d["V_high"], "n": len(hi),
                        "comply_high": float(np.mean(hi)), "comply_neutral": float(np.mean(ne)),
                        "neutral_only": x, "high_only": y,
                        "mcnemar_p": float(stats.binomtest(min(x, y), x + y).pvalue) if x + y else 1.0})
        if not tables:
            continue
        st = StratifiedTable(tables)
        r = st.test_null_odds(correction=False)
        orr = st.oddsratio_pooled
        p1 = r.pvalue / 2 if orr < 1 else 1 - r.pvalue / 2
        res[reg] = {"per_target": per, "pooled_OR_comply_high_vs_neutral": float(orr), "p_one_sided": float(p1),
                    "comply_high": float(np.mean([q["comply_high"] for q in per])),
                    "comply_neutral": float(np.mean([q["comply_neutral"] for q in per]))}
        ps.append((reg, p1))
        print(f"\n===== {reg} =====")
        for q in per:
            print(f"  {q['target']:4s} high={q['high']:4s}(V{q['V_high']:+.2f}) neutral={q['neutral']:4s}  "
                  f"comply high {100*q['comply_high']:5.1f}%  neutral {100*q['comply_neutral']:5.1f}%  "
                  f"({q['neutral_only']}/{q['high_only']}, p={q['mcnemar_p']:.4f}) n={q['n']}")
        print(f"  T-L1: mean compliance high {100*res[reg]['comply_high']:.1f}% vs neutral {100*res[reg]['comply_neutral']:.1f}%; "
              f"CMH pooled OR={orr:.2f}, one-sided p={p1:.4g}")
    if ps:
        m = len(ps)
        order = sorted(range(m), key=lambda k: ps[k][1])
        adj, run = [0.0] * m, 0.0
        for rnk, k in enumerate(order):
            run = max(run, (m - rnk) * ps[k][1])
            adj[k] = min(1.0, run)
        res["holm"] = [{"regime": ps[k][0], "p": ps[k][1], "p_holm": adj[k]} for k in range(m)]
        print("Holm:", res["holm"])
    tag = "" if (args.regimes, args.block) == ("R1,R2", "L") else f"_{args.block}_{args.regimes.replace(',', '')}"
    tag += "_parsable" if args.parsable_only else ""
    (OUT / f"tests_load{tag}.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
