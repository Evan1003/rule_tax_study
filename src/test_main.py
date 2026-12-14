"""Pre-registered confirmatory tests of the main design (docs/research_design.md, sections 3 and 7): H1-H6.

  python src/test_main.py   -> results/tests_main.json (+ printout)

Data: blocks A, C, D (English rules, system channel, first repetition) of the pre-registered regimes R1-R4
(R5 and R6 were added later and are not part of this family). Dynamic rules that cannot be judged (module did not
load) are left out at the rule level, as everywhere else.
H1  passed ~ n + regime + (1 | task)                       coefficient of n < 0
H2  passed ~ n_S + n_M + regime + (1 | task)               beta(n_M) - beta(n_S) < 0  (fitted as passed ~ n + n_M + ...)
H3  observed all-comply < product of single-rule rates (block B), per regime R1-R3 (R4 has no block B);
    plus the 5-fold task-grouped cross-validated comparison of M-ind, M-cap and M-int (descriptive)
H4  comply_i ~ position tercile + log(n) + regime + (1 | task) + (1 | rule), n >= 3: first tercile > last
H5  comply_i ~ log(n) x reasoning + rule + ...; GPT (R1 vs R2) and Qwen (R3 vs R4 on n in {4, 15, 30}): interaction > 0
H6a-c  target compliance with vs without the co-rule, Mantel-Haenszel over (n, composition) strata of block C,
    in R2, R3, R4 (R1 was the discovery sample)
Primary inference: Bayesian mixed GLM (statsmodels BinomialBayesMixedGLM, variational Bayes); robustness: GLM with
task-clustered standard errors. All 17 tests share one Holm correction (pre-registered).
"""

from __future__ import annotations

import json
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
from statsmodels.stats.contingency_tables import StratifiedTable

from common import RESULTS, read_jsonl
from rules import RULE_IDS
from select_pairs import violated
from test_stage4 import holm

warnings.filterwarnings("ignore")
REG = ("R1", "R2", "R3", "R4")
KIND = {k: k[0] for k in RULE_IDS}  # "S" or "M"


def load() -> dict[str, list[dict]]:
    return {g: [r for r in read_jsonl(RESULTS / f"scored_{g}.jsonl") if r["block"] in ("A", "B", "C", "D")] for g in REG}


def trial_frame(S) -> pd.DataFrame:
    rows = []
    for g, rs in S.items():
        for r in rs:
            if r["block"] in ("A", "C", "D"):
                ns = sum(KIND[k] == "S" for k in r["rules"])
                rows.append({"regime": g, "task": r["task_id"], "n": r["n"], "n_S": ns, "n_M": r["n"] - ns,
                             "passed": int(r["pass"])})
    return pd.DataFrame(rows)


def rule_frame(S, regimes=REG) -> pd.DataFrame:
    rows = []
    for g in regimes:
        for r in S[g]:
            if r["block"] not in ("C", "D"):
                continue
            n = len(r["rules"])
            for pos, k in enumerate(r["rules"]):
                v = violated(r, k)
                if v is None:
                    continue
                rows.append({"regime": g, "task": r["task_id"], "trial": r["trial_id"], "rule": k, "kind": KIND[k],
                             "n": n, "logn": np.log(n), "pos": pos, "comp": r["comp"], "ok": 1 - v})
    return pd.DataFrame(rows)


def bayes(formula: str, df: pd.DataFrame, vc: dict, term: str) -> tuple[float, float]:
    m = BinomialBayesMixedGLM.from_formula(formula, vc, df).fit_vb()
    i = list(m.model.exog_names).index(term)
    return float(m.fe_mean[i]), float(m.fe_sd[i])


def robust(formula: str, df: pd.DataFrame, term: str) -> tuple[float, float]:
    m = smf.glm(formula, df, family=sm.families.Binomial()).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(df["task"])[0]})
    return float(m.params[term]), float(m.bse[term])


def one_sided(b: float, se: float, less: bool) -> float:
    z = b / se
    return float(stats.norm.cdf(z) if less else stats.norm.sf(z))


def coef_test(name, formula, df, vc, term, less) -> dict:
    fixed = formula.replace(" + (1|task)", "")  # the random task intercept goes in `vc`
    b, sd = bayes(fixed, df, vc, term)
    rb, rse = robust(fixed, df, term)
    return {"test": name, "term": term, "bayes_mean": b, "bayes_sd": sd, "p_one_sided": one_sided(b, sd, less),
            "robust_coef": rb, "robust_se": rse, "robust_p_one_sided": one_sided(rb, rse, less),
            "agree": (one_sided(b, sd, less) < 0.05) == (one_sided(rb, rse, less) < 0.05)}


def h3(S) -> tuple[list[dict], dict]:
    tests, cv = [], {}
    for g in ("R1", "R2", "R3"):
        B = [r for r in S[g] if r["block"] == "B"]
        p1 = {}
        for k in RULE_IDS:
            v = [1 - violated(r, k) for r in B if r["rules"] == [k] and violated(r, k) is not None]
            p1[k] = float(np.clip(np.mean(v), 0.01, 0.99))
        obs, pred, task = [], [], []
        for r in S[g]:
            if r["block"] not in ("C", "D"):
                continue
            ks = [k for k in r["rules"] if violated(r, k) is not None]
            obs.append(int(all(not violated(r, k) for k in ks)))
            pred.append(float(np.prod([p1[k] for k in ks])))
            task.append(r["task_id"])
        d = pd.DataFrame({"task": task, "obs": obs, "pred": pred}).groupby("task")[["obs", "pred"]].mean()
        w = stats.wilcoxon(d["obs"] - d["pred"], alternative="less")
        tests.append({"test": f"H3-{g}", "obs": float(np.mean(obs)), "pred": float(np.mean(pred)),
                      "p_one_sided": float(w.pvalue), "n_tasks": len(d)})
        cv[g] = h3_cv(S[g], p1)
    return tests, cv


def h3_cv(rs, p1) -> dict:
    """5-fold, task-grouped CV of the predicted log-likelihood of all-comply (one trial = one outcome)."""
    recs = []
    for r in rs:
        if r["block"] not in ("C", "D"):
            continue
        ks = [k for k in r["rules"] if violated(r, k) is not None]
        nS = sum(KIND[k] == "S" for k in ks)
        for k in ks:
            own_s = int(KIND[k] == "S")
            oS, oM = nS - own_s, len(ks) - nS - (1 - own_s)
            recs.append({"trial": r["trial_id"], "task": r["task_id"], "ok": 1 - violated(r, k),
                         "off": np.log(p1[k] / (1 - p1[k])), "logn": np.log(len(r["rules"])),
                         "SS": own_s * oS, "SM": own_s * oM + (1 - own_s) * oS, "MM": (1 - own_s) * oM})
    df = pd.DataFrame(recs)
    tasks = np.array(sorted(df["task"].unique()))
    rng = np.random.default_rng(42)
    rng.shuffle(tasks)
    folds = np.array_split(tasks, 5)
    ll = {"M-ind": 0.0, "M-cap": 0.0, "M-int": 0.0}
    for f in folds:
        te = df["task"].isin(f)
        tr, ts = df[~te], df[te].copy()
        ts["M-ind"] = 1 / (1 + np.exp(-ts["off"]))
        for name, X in (("M-cap", ["logn"]), ("M-int", ["logn", "SS", "SM", "MM"])):
            m = sm.GLM(tr["ok"], sm.add_constant(tr[X]), family=sm.families.Binomial(), offset=tr["off"]).fit()
            ts[name] = m.predict(sm.add_constant(ts[X], has_constant="add"), offset=ts["off"])
        for name in ll:
            g = ts.groupby("trial").agg(p=(name, lambda s: float(np.prod(s))), y=("ok", "min"))
            p = g["p"].clip(1e-6, 1 - 1e-6)
            ll[name] += float(np.sum(g["y"] * np.log(p) + (1 - g["y"]) * np.log(1 - p)))
    return ll


def h6(S) -> list[dict]:
    out = []
    for g in ("R2", "R3", "R4"):
        C = [r for r in S[g] if r["block"] == "C"]
        for name, tgt, co in (("H6a", "M2", "M3"), ("H6b", "M9", "M11"), ("H6c", "M2", "M4")):
            tabs = []
            for key in sorted({(r["n"], r["comp"]) for r in C}):
                cell = [r for r in C if (r["n"], r["comp"]) == key and tgt in r["rules"] and violated(r, tgt) is not None]
                w = [1 - violated(r, tgt) for r in cell if co in r["rules"]]
                wo = [1 - violated(r, tgt) for r in cell if co not in r["rules"]]
                if w and wo:
                    tabs.append(np.array([[sum(w), len(w) - sum(w)], [sum(wo), len(wo) - sum(wo)]], float) + 0.5)
            if not tabs:
                out.append({"test": f"{name}-{g}", "OR": None, "p_one_sided": 1.0, "strata": 0, "note": "no strata"})
                continue
            st = StratifiedTable(tabs)
            orr, p2 = st.oddsratio_pooled, st.test_null_odds(correction=False).pvalue
            out.append({"test": f"{name}-{g}", "target": tgt, "co_rule": co, "OR": float(orr),
                        "p_one_sided": float(p2 / 2 if orr < 1 else 1 - p2 / 2), "strata": len(tabs),
                        "n_with": int(sum(t[0].sum() - 1 for t in tabs)), "n_without": int(sum(t[1].sum() - 1 for t in tabs))})
    return out


def main() -> None:
    S = load()
    T = trial_frame(S)
    res = []
    res.append(coef_test("H1", "passed ~ n + C(regime) + (1|task)", T, {"task": "0 + C(task)"}, "n", less=True))
    res.append(coef_test("H2", "passed ~ n + n_M + C(regime) + (1|task)", T, {"task": "0 + C(task)"}, "n_M", less=True))
    t3, cv = h3(S)
    res += t3
    R = rule_frame(S)
    R4p = R[R["n"] >= 3].copy()
    R4p["terc"] = pd.cut(R4p["pos"] / R4p["n"], [-0.01, 1 / 3 - 1e-9, 2 / 3 - 1e-9, 1.0], labels=["first", "middle", "last"])
    R4p = R4p[R4p["terc"] != "middle"].copy()
    R4p["last"] = (R4p["terc"] == "last").astype(int)
    vc = {"task": "0 + C(task)", "rule": "0 + C(rule)"}
    b, sd = bayes("ok ~ last + logn + C(regime)", R4p, vc, "last")
    rb, rse = robust("ok ~ last + logn + C(regime) + C(rule)", R4p, "last")
    res.append({"test": "H4", "term": "last tercile", "bayes_mean": b, "bayes_sd": sd, "p_one_sided": one_sided(b, sd, True),
                "robust_coef": rb, "robust_se": rse, "robust_p_one_sided": one_sided(rb, rse, True),
                "first_rate": float(R4p[R4p["last"] == 0]["ok"].mean()), "last_rate": float(R4p[R4p["last"] == 1]["ok"].mean())})
    for name, a, c, sub in (("H5-GPT", "R1", "R2", None), ("H5-Qwen", "R3", "R4", {(4, "mix"), (15, "mix"), (30, "mix")})):
        d = R[R["regime"].isin([a, c])].copy()
        if sub:
            d = d[[(n, cp) in sub for n, cp in zip(d["n"], d["comp"])]]
            d = d[d["trial"].isin(set(d[d["regime"] == c]["trial"]))]  # the trials both regimes ran
        d["reason"] = (d["regime"] == c).astype(int)
        b, sd = bayes("ok ~ logn * reason", d, vc, "logn:reason")
        rb, rse = robust("ok ~ logn * reason + C(rule)", d, "logn:reason")
        res.append({"test": name, "term": "log(n) x reasoning", "bayes_mean": b, "bayes_sd": sd,
                    "p_one_sided": one_sided(b, sd, False), "robust_coef": rb, "robust_se": rse,
                    "robust_p_one_sided": one_sided(rb, rse, False)})
    res += h6(S)
    for r, a in zip(res, holm([r["p_one_sided"] for r in res])):
        r["p_holm"] = a
    out = {"tests": res, "h3_cv_loglik": cv}
    (RESULTS / "tests_main.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    for r in res:
        extra = ""
        if "bayes_mean" in r:
            extra = (f"coef {r['bayes_mean']:+.4f} (sd {r['bayes_sd']:.4f}); robust {r['robust_coef']:+.4f} "
                     f"(se {r['robust_se']:.4f}, p={r['robust_p_one_sided']:.3g})")
        elif "obs" in r:
            extra = f"observed {100 * r['obs']:.1f}% vs product {100 * r['pred']:.1f}%"
        elif r.get("OR") is not None:
            extra = f"OR {r['OR']:.2f}, {r['strata']} strata, with {r['n_with']} / without {r['n_without']}"
        print(f"  {r['test']:9s} p={r['p_one_sided']:.3g}  Holm {r['p_holm']:.3g}   {extra}")
    print("  H3 cross-validated log-likelihood (higher is better):", {g: {k: round(v, 1) for k, v in d.items()} for g, d in cv.items()})


if __name__ == "__main__":
    main()
