"""Pre-registered confirmatory tests of the follow-up (docs/followup_design.md).

  python src/test_followup.py   -> results/followup/tests.json (+ printout)

D(i, j) = P(comply j | j alone, block U) - P(comply j | i and j together, block P), paired by task.
T1: predicted-group D > matched control-group D  (one-sided Wilcoxon signed-rank over matched pairs)
T2: Spearman(V(i->j), D(i, j)) > 0 over all selected pairs (one-sided)
T3: share of predicted pairs with an individual exact McNemar p < 0.05 (descriptive)
Holm over {T1, T2} x {R1, R2}.
"""

from __future__ import annotations

import json

import numpy as np
from scipy import stats

from common import RESULTS, read_jsonl
from select_pairs import violated

OUT = RESULTS / "followup"


def holm(ps):
    order = np.argsort(ps)
    adj, run, m = [0.0] * len(ps), 0.0, len(ps)
    for r, i in enumerate(order):
        run = max(run, (m - r) * ps[i])
        adj[i] = min(1.0, run)
    return adj


def main() -> None:
    pred = json.loads((OUT / "predictions.json").read_text(encoding="utf-8"))
    pairs = pred["pairs"]
    results, flat = {}, []
    for reg in ("R1", "R2"):
        rows = read_jsonl(RESULTS / f"scored_{reg}.jsonl")
        U = {(r["task_id"], r["rules"][0]): r for r in rows if r["block"] == "U"}
        P = {}
        for r in rows:
            if r["block"] == "P":
                i_j = r["trial_id"].split("|")[2]
                P[(r["task_id"], i_j)] = r
        per = []
        for p in pairs:
            i, j = p["i"], p["j"]
            a, b = [], []
            for (t, ij), rp in P.items():
                if ij != f"{i}+{j}" or (t, j) not in U:
                    continue
                va, vb = violated(U[(t, j)], j), violated(rp, j)
                if va is None or vb is None:
                    continue
                a.append(1 - va)
                b.append(1 - vb)
            if not a:
                continue
            x = sum(1 for u, v in zip(a, b) if u and not v)   # complied alone, violated in pair
            y = sum(1 for u, v in zip(a, b) if v and not u)
            pm = stats.binomtest(min(x, y), x + y).pvalue if x + y else 1.0
            D = float(np.mean(a) - np.mean(b))
            per.append({**p, "n": len(a), "comply_alone": float(np.mean(a)), "comply_pair": float(np.mean(b)),
                        "D": D, "alone_only": x, "pair_only": y, "mcnemar_p": pm})
        if len(per) < len(pairs):
            print(f"{reg}: only {len(per)}/{len(pairs)} pairs have data yet")
        P_ = [q for q in per if q["group"] == "predicted"]
        C_ = {(q["j"], q["matched_to"]): q for q in per if q["group"] == "control"}
        diffs = [q["D"] - C_[(q["j"], q["i"])]["D"] for q in P_ if (q["j"], q["i"]) in C_]
        t1 = stats.wilcoxon(diffs, alternative="greater") if diffs and any(diffs) else None
        rho = stats.spearmanr([q["V"] for q in per], [q["D"] for q in per], alternative="greater") if len(per) > 3 else None
        res = {"pairs": per,
               "T1": {"n_matched": len(diffs), "mean_D_predicted": float(np.mean([q["D"] for q in P_])) if P_ else None,
                      "mean_D_control": float(np.mean(list(q["D"] for q in C_.values()))) if C_ else None,
                      "median_diff": float(np.median(diffs)) if diffs else None,
                      "p": float(t1.pvalue) if t1 else None},
               "T2": {"rho": float(rho.statistic) if rho else None, "p": float(rho.pvalue) if rho else None},
               "T3": {"significant": sum(q["mcnemar_p"] < 0.05 and q["D"] > 0 for q in P_), "of": len(P_)}}
        results[reg] = res
        for k in ("T1", "T2"):
            if res[k]["p"] is not None and not np.isnan(res[k]["p"]):  # undefined when there is no variance
                flat.append((reg, k, res[k]["p"]))
        print(f"\n===== {reg} =====")
        for q in sorted(per, key=lambda q: (q["group"] != "predicted", -q["V"])):
            print(f"  {q['group']:9s} {q['i']:>4s}->{q['j']:<4s} V={q['V']:+.2f}  alone {100*q['comply_alone']:5.1f}%  "
                  f"with i {100*q['comply_pair']:5.1f}%  D={100*q['D']:+5.1f}pp  ({q['alone_only']}/{q['pair_only']}, p={q['mcnemar_p']:.4f}) n={q['n']}")
        print(f"  T1 mean D predicted {100*res['T1']['mean_D_predicted']:+.1f}pp vs control {100*res['T1']['mean_D_control']:+.1f}pp; "
              f"Wilcoxon one-sided p={res['T1']['p']}")
        print(f"  T2 Spearman rho={res['T2']['rho']} one-sided p={res['T2']['p']}")
        print(f"  T3 predicted pairs individually significant: {res['T3']['significant']}/{res['T3']['of']}")
    if flat:
        adj = holm([p for *_, p in flat])
        results["holm"] = [{"regime": r, "test": k, "p": p, "p_holm": a} for (r, k, p), a in zip(flat, adj)]
        print("\nHolm:", ", ".join(f"{r}-{k}: p={p:.4g} -> {a:.4g}" for (r, k, p), a in zip(flat, adj)))
    (OUT / "tests.json").write_text(json.dumps(results, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
