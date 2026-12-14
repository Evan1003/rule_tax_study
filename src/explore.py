"""Interim analysis printout (will be folded into analyze.py for the paper).

  python src/explore.py --regimes R1,R2
"""

from __future__ import annotations

import argparse
import json
import math
import warnings
from collections import defaultdict

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

from common import RESULTS, read_jsonl
from rules import M_IDS, REALISM, RULE_IDS, S_IDS

warnings.filterwarnings("ignore")


def load(reg):
    return [r for r in read_jsonl(RESULTS / f"scored_{reg}.jsonl")]


def mcnemar(a, b):
    x = sum(1 for i, j in zip(a, b) if i and not j)
    y = sum(1 for i, j in zip(a, b) if j and not i)
    return x, y, (stats.binomtest(min(x, y), x + y).pvalue if x + y else 1.0)


def paired(rows, key_a, key_b):
    """pass of trial set A vs trial set B on the same tasks; key_* = predicate on row."""
    A = {r["task_id"]: r["pass"] for r in rows if key_a(r)}
    B = {r["task_id"]: r["pass"] for r in rows if key_b(r)}
    t = sorted(set(A) & set(B))
    x, y, p = mcnemar([A[i] for i in t], [B[i] for i in t])
    return len(t), 100 * np.mean([A[i] for i in t]), 100 * np.mean([B[i] for i in t]), x, y, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--regimes", default="R1,R2")
    ap.add_argument("--feasible-only", action="store_true")
    a = ap.parse_args()
    feas = {}
    for r in read_jsonl(RESULTS / "feasibility.jsonl"):
        feas[r["task_id"]] = feas.get(r["task_id"], False) or r["feasible"]
    for reg in a.regimes.split(","):
        rows = load(reg)
        if a.feasible_only:
            rows = [r for r in rows if feas.get(r["task_id"])]
        if not rows:
            continue
        print(f"\n#################### {reg}: {len(rows)} scored trials ####################")
        core = [r for r in rows if r["block"] in ("A", "C", "D")]
        # ---- H1/H2 GEE
        df = pd.DataFrame([{"task": r["task_id"], "n": r["n"], "ok": int(r["pass"]),
                            "nS": sum(k in S_IDS for k in r["rules"]), "nM": sum(k in M_IDS for k in r["rules"]),
                            "nCommon": sum(REALISM[k] == "common" for k in r["rules"]),
                            "nUncommon": sum(REALISM[k] == "uncommon" for k in r["rules"])} for r in core])
        for f in ("ok ~ n", "ok ~ nS + nM", "ok ~ nCommon + nUncommon"):
            m = smf.gee(f, groups="task", data=df, family=sm.families.Binomial(),
                        cov_struct=sm.cov_struct.Exchangeable()).fit()
            terms = [t for t in m.params.index if t != "Intercept"]
            print(f"GEE {f:28s}", "  ".join(f"{t}: OR/rule={math.exp(m.params[t]):.4f} p={m.pvalues[t]:.4f}" for t in terms))
        if {"nS", "nM"} <= set(df):
            m = smf.gee("ok ~ nS + nM", groups="task", data=df, family=sm.families.Binomial(),
                        cov_struct=sm.cov_struct.Exchangeable()).fit()
            d = m.params["nM"] - m.params["nS"]
            cov = m.cov_params()
            se = math.sqrt(cov.loc["nM", "nM"] + cov.loc["nS", "nS"] - 2 * cov.loc["nM", "nS"])
            print(f"   H2 nM - nS (log-odds/rule) = {d:+.4f}, one-sided p(M worse) = {stats.norm.cdf(d / se):.4f}")
        # ---- dose table
        cells = defaultdict(list)
        for r in core:
            cells[(r["n"], r["comp"])].append(r)
        print(" n comp  pass  all-comply  useful  loc  timeout")
        for k in sorted(cells):
            rs = cells[k]
            ce = [x["comply_every"] for x in rs if x["comply_every"] is not None]
            print(f"{k[0]:2d} {k[1]:5s} {100*np.mean([x['pass'] for x in rs]):5.1f} "
                  f"{(100*np.mean(ce)) if ce else float('nan'):10.1f} "
                  f"{100*np.mean([x['pass'] and (x['comply_every'] in (None, True)) for x in rs]):7.1f} "
                  f"{np.mean([x['loc'] for x in rs]):4.0f} {100*np.mean([x['timeout'] for x in rs]):6.1f}")
        # ---- length control (F), channel (G), noise (H)
        is_ = lambda b, n=None, comp=None, ch="system", rep=1: (lambda r: r["block"] == b and (n is None or r["n"] == n)  # noqa: E731
                                                               and (comp is None or r["comp"] == comp)
                                                               and r.get("channel", "system") == ch and r.get("rep", 1) == rep)
        print("\n-- length control (paired McNemar: tasks, passA%, passB%, A-only, B-only, p)")
        for lbl, ka, kb in [("n=0 vs irrelevant-15", is_("A"), is_("F", 15)),
                            ("n=0 vs irrelevant-30", is_("A"), is_("F", 30)),
                            ("irrelevant-30 vs relevant-30", is_("F", 30), is_("D")),
                            ("irrelevant-15 vs relevant-15 mix", is_("F", 15), is_("C", 15, "mix")),
                            ("n=0 vs relevant-30", is_("A"), is_("D"))]:
            print(f"   {lbl:34s}", "%d  %.1f  %.1f  %d  %d  p=%.4f" % paired(rows, ka, kb))
        print("-- channel: system vs user message")
        for lbl, ka, kb in [("n=8 mix", is_("C", 8, "mix"), is_("G", 8, "mix", "user")),
                            ("n=30", is_("D"), is_("G", 30, "mix", "user"))]:
            print(f"   {lbl:34s}", "%d  %.1f  %.1f  %d  %d  p=%.4f" % paired(rows, ka, kb))
            A = {r["task_id"]: r for r in rows if ka(r)}
            B = {r["task_id"]: r for r in rows if kb(r)}
            t = sorted(set(A) & set(B))
            print(f"      all-comply system {100*np.mean([A[i]['comply_every'] for i in t]):.1f}%  user {100*np.mean([B[i]['comply_every'] for i in t]):.1f}%;"
                  f"  rule-level system {100*np.mean([A[i]['comply_rate'] for i in t]):.1f}%  user {100*np.mean([B[i]['comply_rate'] for i in t]):.1f}%")
        print("-- noise floor: exact repeat")
        for lbl, ka, kb in [("n=0 rep1 vs rep2", is_("A"), is_("H", 0, rep=2)), ("n=30 rep1 vs rep2", is_("D"), is_("H", 30, "mix", rep=2))]:
            print(f"   {lbl:34s}", "%d  %.1f  %.1f  %d  %d  p=%.4f" % paired(rows, ka, kb))
        # ---- H6 displacement (confirmatory for R2+)
        C = [r for r in rows if r["block"] == "C"]
        print("-- H6 displacement (Mantel-Haenszel over (n,comp) strata; OR<1 = co-rule lowers target compliance)")
        for tgt, co in [("M2", "M3"), ("M9", "M11"), ("M2", "M4")]:
            tabs = []
            for n in (2, 4, 8, 15):
                for comp in ("M", "mix"):
                    cell = [r for r in C if r["n"] == n and r["comp"] == comp and tgt in r["rules"]
                            and (tgt not in ("M6", "M7", "M11") or r["dyn_determinable"])]
                    w = [r["comply"][tgt] for r in cell if co in r["rules"]]
                    wo = [r["comply"][tgt] for r in cell if co not in r["rules"]]
                    if w and wo:
                        tabs.append(np.array([[sum(w), len(w) - sum(w)], [sum(wo), len(wo) - sum(wo)]]) + 0.5)
            st = StratifiedTable(tabs)
            res = st.test_null_odds()
            orr = st.oddsratio_pooled
            p1 = res.pvalue / 2 if orr < 1 else 1 - res.pvalue / 2
            print(f"   {tgt} with/without {co}: pooled OR={orr:.2f}  one-sided p={p1:.4f}  strata={len(tabs)}")
        # ---- H3 independence: observed all-comply vs product of single-rule rates (block B)
        B = [r for r in rows if r["block"] == "B"]
        if B:
            p1 = {k: np.mean([r["comply"][k] for r in B if r["rules"] == [k]]) for k in RULE_IDS}
            obs, pred = [], []
            for r in rows:
                if r["block"] in ("C", "D") and r["rules"]:
                    obs.append(r["comply_every"])
                    pred.append(np.prod([p1[k] for k in r["rules"]]))
            dfp = pd.DataFrame({"n": [len(r["rules"]) for r in rows if r["block"] in ("C", "D") and r["rules"]], "obs": obs, "pred": pred})
            print("-- H3 independence: observed all-comply vs product of isolated rates")
            print(dfp.groupby("n")[["obs", "pred"]].mean().mul(100).round(1).to_string())
            print("   isolated single-rule compliance (block B):", {k: round(100 * v) for k, v in p1.items()})


if __name__ == "__main__":
    main()
