"""Pre-registered stage-4 tests (docs/followup_design.md, sections 4.3-4.5), regime R1.

  python src/test_stage4.py   -> results/followup/tests_stage4.json (+ printout)

T-H1/2/3  intervention (block LH vs the stage-3 high arm), CMH by target, one-sided, Holm over three
T-D       dose response (block LD + block L as k=13): GEE logit, one-sided arm x k interaction < 0
T-G1/2    generalization (block LG; T-G2 also uses block L), Holm over two
T-X (R3, R5) and T-R (block LR) use src/test_load.py.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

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


def paired(rows, key_a, key_b, j):
    """Paired compliance with j for two trial-id maps keyed by task."""
    a, b = [], []
    for t, ra in key_a.items():
        rb = key_b.get(t)
        if rb is None:
            continue
        va, vb = violated(ra, j), violated(rb, j)
        if va is None or vb is None:
            continue
        a.append(1 - va)
        b.append(1 - vb)
    return a, b


def cmh(strata, lower_first: bool):
    """strata: list of (first, second) 0/1 compliance lists. One-sided: H1 says first arm complies less
    (lower_first=True) or more (False)."""
    tabs = [np.array([[sum(x), len(x) - sum(x)], [sum(y), len(y) - sum(y)]], float) + 0.5 for x, y in strata if x]
    st = StratifiedTable(tabs)
    orr, p2 = st.oddsratio_pooled, st.test_null_odds(correction=False).pvalue
    p1 = p2 / 2 if (orr < 1) == lower_first else 1 - p2 / 2
    return float(orr), float(p1)


def per_line(name, x, y):
    u = sum(1 for p, q in zip(x, y) if p and not q)
    v = sum(1 for p, q in zip(x, y) if q and not p)
    pm = stats.binomtest(min(u, v), u + v).pvalue if u + v else 1.0
    return {"name": name, "n": len(x), "first": float(np.mean(x)), "second": float(np.mean(y)),
            "first_only": u, "second_only": v, "mcnemar_p": float(pm)}


def by(rows, block, field_fn):
    return {field_fn(r["trial_id"]): r for r in rows if r["block"] == block}


def main() -> None:
    rows = read_jsonl(RESULTS / "scored_R1.jsonl")
    load = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    s4 = json.loads((OUT / "stage4_design.json").read_text(encoding="utf-8"))
    L = {r["trial_id"]: r for r in rows if r["block"] == "L"}
    res = {}

    # ---------------- intervention
    LH = {r["trial_id"]: r for r in rows if r["block"] == "LH"}
    if LH:
        arms = {"hint": [], "generic": [], "hint_vs_generic": []}
        lines = []
        for d in load:
            j = d["target"]
            hi = {tid.split("|")[1]: r for tid, r in L.items() if tid.endswith(f"|{j}|high")}
            hn = {tid.split("|")[1]: r for tid, r in LH.items() if tid.endswith(f"|{j}|hint")}
            ge = {tid.split("|")[1]: r for tid, r in LH.items() if tid.endswith(f"|{j}|generic")}
            for k, (A, B) in {"hint": (hn, hi), "generic": (ge, hi), "hint_vs_generic": (hn, ge)}.items():
                x, y = paired(rows, A, B, j)
                arms[k].append((x, y))
                lines.append({"target": j, "test": k, **per_line(k, x, y)})
        tests = {f"T-H{n}": (k, *cmh(arms[k], lower_first=False)) for n, k in enumerate(arms, 1)}
        adj = holm([p for _, _, p in tests.values()])
        # side effects: pass rate and all-30 compliance of the asked rules, per arm
        side = {}
        for name, src in (("none", [r for tid, r in L.items() if tid.endswith("|high")]),
                          ("hint", [r for tid, r in LH.items() if tid.endswith("|hint")]),
                          ("generic", [r for tid, r in LH.items() if tid.endswith("|generic")])):
            side[name] = {"pass": float(np.mean([r["pass"] for r in src])),
                          "comply_every": float(np.mean([r["comply_every"] for r in src])),
                          "target_comply": float(np.mean([1 - violated(r, r["trial_id"].split("|")[2]) for r in src
                                                          if violated(r, r["trial_id"].split("|")[2]) is not None]))}
        res["intervention"] = {"tests": {k: {"compare": v[0], "OR": v[1], "p_one_sided": v[2], "p_holm": a}
                                         for (k, v), a in zip(tests.items(), adj)},
                               "per_target": lines, "side_effects": side}
        print("===== intervention (first arm vs second arm, target compliance)")
        for q in lines:
            print(f"  {q['target']:4s} {q['test']:16s} {100*q['first']:5.1f}% vs {100*q['second']:5.1f}%  "
                  f"({q['first_only']}/{q['second_only']}, p={q['mcnemar_p']:.4f}) n={q['n']}")
        for k, v in res["intervention"]["tests"].items():
            print(f"  {k} {v['compare']}: OR={v['OR']:.2f} one-sided p={v['p_one_sided']:.4g} Holm {v['p_holm']:.4g}")
        print("  side effects:", side)

    # ---------------- dose response
    LD = [r for r in rows if r["block"] == "LD"]
    if LD:
        recs = []
        for d in s4["dose"]:
            j = d["target"]
            for r in LD:
                _, t, jj, k, arm = r["trial_id"].split("|")
                if jj == j and violated(r, j) is not None:
                    recs.append({"task": t, "target": j, "k": int(k[1:]), "high": int(arm == "high"), "ok": 1 - violated(r, j)})
            for tid, r in L.items():
                _, t, jj, arm = tid.split("|")
                if jj == j and violated(r, j) is not None:
                    recs.append({"task": t, "target": j, "k": 13, "high": int(arm == "high"), "ok": 1 - violated(r, j)})
        df = pd.DataFrame(recs)
        df["cluster"] = df["task"] + "|" + df["target"]
        m = smf.gee("ok ~ C(target) + high * k", groups="cluster", data=df, family=sm.families.Binomial(),
                    cov_struct=sm.cov_struct.Exchangeable()).fit()
        b, se = m.params["high:k"], m.bse["high:k"]
        p1 = float(stats.norm.cdf(b / se))
        tab = df.groupby(["target", "k", "high"])["ok"].mean().unstack("high")
        res["dose"] = {"coef_high_x_k": float(b), "se": float(se), "p_one_sided": p1,
                       "table": {f"{t}|k{k}": {"neutral": float(v[0]), "high": float(v[1])} for (t, k), v in tab.iterrows()}}
        print("===== dose response (compliance neutral / high)")
        print((100 * tab).round(1).to_string())
        print(f"  T-D high x k = {b:+.4f} (SE {se:.4f}), one-sided p={p1:.4g}")

    # ---------------- generalization
    LG = [r for r in rows if r["block"] == "LG"]
    if LG:
        strata, pairs = [], []
        for g in s4["generalization"]:
            ih, j = g["high"], g["target"]
            hi = {r["trial_id"].split("|")[1]: r for r in LG if r["trial_id"].split("|")[2] == f"{ih}>{j}"
                  and r["trial_id"].endswith("|high")}
            ne = {r["trial_id"].split("|")[1]: r for r in LG if r["trial_id"].split("|")[2] == f"{ih}>{j}"
                  and r["trial_id"].endswith("|neutral")}
            x, y = paired(rows, hi, ne, j)
            strata.append((x, y))
            pairs.append({"source": "LG", "pair": f"{ih}>{j}", "dV": g["V_high"] - g["V_neutral"],
                          "D": float(np.mean(y) - np.mean(x)) if x else None, **per_line("high_vs_neutral", x, y)})
        for d in load:
            j = d["target"]
            hi = {tid.split("|")[1]: r for tid, r in L.items() if tid.endswith(f"|{j}|high")}
            ne = {tid.split("|")[1]: r for tid, r in L.items() if tid.endswith(f"|{j}|neutral")}
            x, y = paired(rows, hi, ne, j)
            pairs.append({"source": "L", "pair": f"{d['high']}>{j}", "dV": d["V_high"] - d["V_neutral"],
                          "D": float(np.mean(y) - np.mean(x)), **per_line("high_vs_neutral", x, y)})
        orr, p1 = cmh(strata, lower_first=True)
        ok = [q for q in pairs if q["D"] is not None]
        rho = stats.spearmanr([q["dV"] for q in ok], [q["D"] for q in ok], alternative="greater")
        adj = holm([p1, float(rho.pvalue)])
        res["generalization"] = {"T-G1": {"OR": orr, "p_one_sided": p1, "p_holm": adj[0]},
                                 "T-G2": {"rho": float(rho.statistic), "p_one_sided": float(rho.pvalue),
                                          "p_holm": adj[1], "n_pairs": len(ok)}, "pairs": pairs}
        print("===== generalization (compliance high vs neutral)")
        for q in pairs:
            print(f"  {q['source']:2s} {q['pair']:9s} dV={q['dV']:+.2f}  {100*q['first']:5.1f}% vs {100*q['second']:5.1f}%  "
                  f"D={100*q['D']:+5.1f}pp ({q['second_only']}/{q['first_only']}, p={q['mcnemar_p']:.4f}) n={q['n']}")
        print(f"  T-G1 CMH OR={orr:.2f} one-sided p={p1:.4g} (Holm {adj[0]:.4g});  "
              f"T-G2 Spearman rho={rho.statistic:.2f} p={rho.pvalue:.4g} (Holm {adj[1]:.4g}), {len(ok)} pairs")

    # ---------------- 4.7: R2 at k = 25 (T-D2), with R2 at k = 13 (block L) for description
    rows2 = read_jsonl(RESULTS / "scored_R2.jsonl")
    if any(r["block"] == "LD" for r in rows2):
        out, strata = {}, []
        for d in s4["dose"]:
            j = d["target"]
            for k, blk, suf in ((25, "LD", f"|{j}|k25|"), (13, "L", f"|{j}|")):
                hi = {r["trial_id"].split("|")[1]: r for r in rows2 if r["block"] == blk and suf in r["trial_id"] + "|"
                      and r["trial_id"].endswith("|high")}
                ne = {r["trial_id"].split("|")[1]: r for r in rows2 if r["block"] == blk and suf in r["trial_id"] + "|"
                      and r["trial_id"].endswith("|neutral")}
                x, y = paired(rows2, hi, ne, j)
                if k == 25:
                    strata.append((x, y))
                out[f"{j}|k{k}"] = per_line("high_vs_neutral", x, y)
        orr, p1 = cmh(strata, lower_first=True)
        res["R2_k25"] = {"T-D2": {"OR": orr, "p_one_sided": p1}, "per_target": out}
        print("===== R2: reasoning, high load (compliance high vs neutral)")
        for k, q in out.items():
            print(f"  {k:8s} {100*q['first']:5.1f}% vs {100*q['second']:5.1f}%  ({q['second_only']}/{q['first_only']}, "
                  f"p={q['mcnemar_p']:.4f}) n={q['n']}")
        print(f"  T-D2 CMH OR={orr:.2f} one-sided p={p1:.4g}")

    (OUT / "tests_stage4.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
