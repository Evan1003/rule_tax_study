"""Pre-registered stage-7 tests (docs/followup_design.md, stage 7). Only stage-7 trials enter the tests.

  python src/test_stage7.py   -> results/followup/tests_stage7.json (+ printout)

T-W1/2  word priming (block LW, R1): clean vs trig wording, CMH over rule x context, Holm over two
T-Q1/2/3 second round on Qwen (block RQ, R3): exact McNemar on comply_every, Holm over three
T-D3    dose curve (block LD2, R1): GEE ok ~ C(target) + high * mid (mid = k in {6, 10}), one-sided < 0
"""

from __future__ import annotations

import ast
import json

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats

from common import RESULTS, extract_code, read_jsonl
from select_pairs import violated
from test_stage4 import per_line
from test_stage5 import cmh, family, mcnemar_one, show

OUT = RESULTS / "followup"


def construct(code: str, j: str):
    """1 if the trigger construct is present (M4: imports typing; M15: a try statement), None if unparsable."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    for n in ast.walk(tree):
        if j == "M4" and isinstance(n, ast.Import) and any(a.name.split(".")[0] == "typing" for a in n.names):
            return 1
        if j == "M4" and isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "typing":
            return 1
        if j == "M15" and isinstance(n, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            return 1
    return 0


def main() -> None:
    res = {}
    rows1 = read_jsonl(RESULTS / "scored_R1.jsonl")
    blocks1 = {r["block"] for r in rows1}

    # ---------------- 7.1 word priming
    if "LW" in blocks1:
        raw = {r["trial_id"]: r["text"] for r in read_jsonl(RESULTS / "raw_R1.jsonl") if r["trial_id"].startswith("LW|")}
        S = {r["trial_id"]: r for r in rows1 if r["block"] == "LW"}
        strata_c, strata_k, lines = [], [], []
        for j, ctxs in (("M4", ("load", "disp")), ("M15", ("alone", "load"))):
            for ctx in ctxs:
                tasks = sorted({tid.split("|")[1] for tid in S if f"|{j}|{ctx}|" in tid})
                get = lambda t, w: S.get(f"LW|{t}|{j}|{ctx}|{w}")
                comp, cons = {}, {}
                for w in ("neg", "trig", "clean"):
                    comp[w] = {t: (None if get(t, w) is None else violated(get(t, w), j)) for t in tasks}
                    cons[w] = {t: (None if get(t, w) is None else construct(extract_code(raw[get(t, w)["trial_id"]])[0], j))
                               for t in tasks}

                def pair(d, a, b):
                    ks = [t for t in tasks if d[a][t] is not None and d[b][t] is not None]
                    return [1 - d[a][t] for t in ks], [1 - d[b][t] for t in ks]

                x, y = pair(comp, "clean", "trig")
                strata_c.append((x, y))
                xc, yc = pair(cons, "clean", "trig")  # 1 = construct absent
                strata_k.append((xc, yc))
                line = {"rule": j, "context": ctx}
                for a, b in (("clean", "trig"), ("clean", "neg"), ("trig", "neg")):
                    line[f"comply_{a}_vs_{b}"] = per_line(f"{a}_vs_{b}", *pair(comp, a, b))
                for w in ("neg", "trig", "clean"):
                    v = [c for c in cons[w].values() if c is not None]
                    line[f"construct_rate_{w}"] = float(np.mean(v)) if v else None
                    line[f"pass_{w}"] = float(np.mean([get(t, w)["pass"] for t in tasks if get(t, w)]))
                lines.append(line)
        tests = {"T-W1": cmh(strata_c, lower_first=False), "T-W2": cmh(strata_k, lower_first=False)}
        family(tests, list(tests))
        res["word_priming"] = {"tests": tests, "per_stratum": lines}
        print("===== 7.1 word priming (target compliance; trigger construct rate)")
        for q in lines:
            c = {w: q[f"comply_{w}_vs_neg"]["first"] if w != "neg" else q["comply_clean_vs_neg"]["second"]
                 for w in ("clean", "trig", "neg")}
            print(f"  {q['rule']:3s} {q['context']:5s} comply neg {100*c['neg']:5.1f}% trig {100*c['trig']:5.1f}% "
                  f"clean {100*c['clean']:5.1f}% | construct neg {100*q['construct_rate_neg']:5.1f}% "
                  f"trig {100*q['construct_rate_trig']:5.1f}% clean {100*q['construct_rate_clean']:5.1f}% | "
                  f"pass {q['pass_neg']:.2f}/{q['pass_trig']:.2f}/{q['pass_clean']:.2f}")
        for k, v in tests.items():
            show(k, v)

    # ---------------- 7.2 second round on Qwen
    rows3 = read_jsonl(RESULTS / "scored_R3.jsonl")
    if any(r["block"] == "RQ" for r in rows3):
        allr = {r["trial_id"]: r for r in rows3}
        raw3 = {r["trial_id"]: r for r in read_jsonl(RESULTS / "raw_R3.jsonl") if not r.get("error")}
        rq = {tid: r for tid, r in allr.items() if r["block"] == "RQ"}
        bases = sorted({tid.split("|", 1)[1].rsplit("|", 1)[0] for tid in rq})
        one, slf, tool, P = [], [], [], {"one": [], "self": [], "tool": []}
        tok = {"one": 0, "self": 0, "tool": 0}
        cost = lambda tid: sum(raw3[tid].get(f, 0) or 0 for f in ("prompt_tokens", "answer_tokens", "reasoning_tokens"))
        for b in bases:
            s = rq.get(f"RQ|{b}|self")
            if s is None or b not in allr:
                continue
            tid_tool = f"RQ|{b}|tool"
            if tid_tool not in rq and f"RQ|{b}|tool" in raw3:
                continue  # tool reply exists but is not scored yet
            t = rq.get(tid_tool, allr[b])
            for k, r in (("one", allr[b]), ("self", s), ("tool", t)):
                P[k].append(int(r["pass"]))
            one.append(int(allr[b]["comply_every"]))
            slf.append(int(s["comply_every"]))
            tool.append(int(t["comply_every"]))
            tok["one"] += cost(b)
            tok["self"] += cost(b) + cost(f"RQ|{b}|self")
            tok["tool"] += cost(b) + (cost(tid_tool) if tid_tool in rq else 0)
        tests = {"T-Q1": mcnemar_one(tool, one), "T-Q2": mcnemar_one(slf, one), "T-Q3": mcnemar_one(tool, slf)}
        family(tests, list(tests))
        passes = {f"{a}_vs_{b}": per_line(f"{a}_vs_{b}", P[a], P[b]) for a, b in (("tool", "one"), ("self", "one"), ("tool", "self"))}
        gap = {}
        for j in ("M4", "S4"):
            for kind in ("one", "self", "tool"):
                for arm in ("high", "neutral"):
                    xs = []
                    for tid, r in allr.items():
                        if r["block"] == "L" and tid.endswith(f"|{j}|{arm}"):
                            rr = r if kind == "one" else rq.get(f"RQ|{tid}|{kind}", r if kind == "tool" else None)
                            if rr is not None and violated(rr, j) is not None:
                                xs.append(1 - violated(rr, j))
                    gap[f"{j}|{kind}|{arm}"] = float(np.mean(xs)) if xs else None
        res["qwen_revision"] = {"tests": tests, "pass_two_sided": passes, "tokens_total": tok, "n": len(one),
                                "displacement_after_repair": gap}
        print("===== 7.2 second round on Qwen (comply_every)")
        for k, v in tests.items():
            show(k, v)
        for k, q in passes.items():
            print(f"  pass {k}: {100*q['first']:.1f}% vs {100*q['second']:.1f}% ({q['first_only']}/{q['second_only']}, two-sided p={q['mcnemar_p']:.4f})")
        print("  tokens:", tok)
        for j in ("M4", "S4"):
            print(f"  {j} high/neutral: " + " | ".join(
                f"{kind} {100*gap[f'{j}|{kind}|high']:.0f}/{100*gap[f'{j}|{kind}|neutral']:.0f}" for kind in ("one", "self", "tool")))

    # ---------------- 7.3 dose curve
    if "LD2" in blocks1:
        recs = []
        for r in rows1:
            if r["block"] not in ("LD", "LD2", "L"):
                continue
            p = r["trial_id"].split("|")
            if r["block"] == "L":
                t, j, arm, k = p[1], p[2], p[3], 13
            else:
                t, j, k, arm = p[1], p[2], int(p[3][1:]), p[4]
            if j not in ("M2", "M4") or violated(r, j) is None:
                continue
            recs.append({"block": r["block"], "task": t, "target": j, "k": k, "high": int(arm == "high"), "ok": 1 - violated(r, j)})
        df = pd.DataFrame(recs)
        df["cluster"] = df["task"] + "|" + df["target"]
        new = df[df["block"] == "LD2"].copy()
        new["mid"] = new["k"].isin([6, 10]).astype(int)
        m = smf.gee("ok ~ C(target) + high * mid", groups="cluster", data=new, family=sm.families.Binomial(),
                    cov_struct=sm.cov_struct.Exchangeable()).fit()
        b, se = m.params["high:mid"], m.bse["high:mid"]
        t3 = {"coef_high_x_mid": float(b), "se": float(se), "ci95": [float(b - 1.96 * se), float(b + 1.96 * se)],
              "p_one_sided": float(stats.norm.cdf(b / se))}
        curve = df.groupby(["target", "k", "high"])["ok"].mean().unstack("high")
        curve["gap_pp"] = 100 * (curve[0] - curve[1])
        df["k2"] = df["k"] ** 2
        q = smf.gee("ok ~ C(target) + high * (k + k2)", groups="cluster", data=df, family=sm.families.Binomial(),
                    cov_struct=sm.cov_struct.Exchangeable()).fit()
        res["dose_curve"] = {"T-D3": t3, "curve": {f"{t}|k{k}": {"neutral": float(v[0]), "high": float(v[1])}
                                                   for (t, k), v in curve[[0, 1]].iterrows()},
                             "descriptive_quadratic": {"high:k": float(q.params["high:k"]), "high:k2": float(q.params["high:k2"]),
                                                       "p_high:k2": float(q.pvalues["high:k2"])}}
        print("===== 7.3 dose curve (compliance neutral / high, gap in pp)")
        print((100 * curve[[0, 1]]).round(1).join(curve["gap_pp"].round(1)).to_string())
        print(f"  T-D3 high x mid = {b:+.3f} (SE {se:.3f}) one-sided p={t3['p_one_sided']:.4g}")
        print(f"  descriptive quadratic: high:k {q.params['high:k']:+.3f}, high:k2 {q.params['high:k2']:+.4f} (p={q.pvalues['high:k2']:.3g})")

    (OUT / "tests_stage7.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
