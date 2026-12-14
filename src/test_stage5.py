"""Pre-registered stage-5 and stage-6 tests (docs/followup_design.md, sections 5.1-5.4, 6.1, 6.2), regime R1.

  python src/test_stage5.py   -> results/followup/tests_stage5.json (+ printout)

T-F1/2/3  positive vs negative wording (LF; controls: LF load neg, block U, block L high), Holm over three
T-S1      rewriting the habit source (LS vs its stage-3 / stage-4 source trial), CMH by context
T-V1/2/3  second round (RV): tool / self / single-shot, exact McNemar on comply_every, Holm over three
T-X1/2    irrelevant background (LX; T-X2 also uses block L), Holm over two
T-F4      ironic dead code, M2 load, (task, rep) pairs from LF + LF2, exact McNemar
T-E1      stage-3 design on HumanEval+ (LE), CMH by target
Each block is skipped while its trials are not scored yet. Every family is reported, significant or not.
"""

from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

from common import RESULTS, extract_code, read_jsonl
from select_pairs import violated
from test_stage4 import holm, paired, per_line

OUT = RESULTS / "followup"
DEAD = re.compile(r"^\s*while\s+(False|0)\s*:", re.M)


def cmh(strata, lower_first: bool) -> dict:
    """As in test_stage4.cmh, plus the 95% CI of the pooled OR (6.4)."""
    tabs = [np.array([[sum(x), len(x) - sum(x)], [sum(y), len(y) - sum(y)]], float) + 0.5 for x, y in strata if x]
    st = StratifiedTable(tabs)
    orr, p2 = st.oddsratio_pooled, st.test_null_odds(correction=False).pvalue
    p1 = p2 / 2 if (orr < 1) == lower_first else 1 - p2 / 2
    lo, hi = st.oddsratio_pooled_confint()
    return {"OR": float(orr), "ci95": [float(lo), float(hi)], "p_one_sided": float(p1)}


def mcnemar_one(x, y) -> dict:
    """Exact one-sided McNemar, H1: x (0/1) is 1 more often than y."""
    u = sum(1 for p, q in zip(x, y) if p and not q)
    v = sum(1 for p, q in zip(x, y) if q and not p)
    p = stats.binomtest(u, u + v, alternative="greater").pvalue if u + v else 1.0
    return {"n": len(x), "first": float(np.mean(x)), "second": float(np.mean(y)),
            "first_only": u, "second_only": v, "p_one_sided": float(p)}


def key(rows, block, pred):
    return {r["trial_id"].split("|")[1]: r for r in rows if r["block"] == block and pred(r["trial_id"])}


def family(res: dict, names: list[str]) -> None:
    adj = holm([res[n]["p_one_sided"] for n in names])
    for n, a in zip(names, adj):
        res[n]["p_holm"] = a


def show(name, d):
    if "OR" in d:
        print(f"  {name}: OR={d['OR']:.2f} [{d['ci95'][0]:.2f}, {d['ci95'][1]:.2f}] one-sided p={d['p_one_sided']:.4g}"
              f" Holm {d.get('p_holm', d['p_one_sided']):.4g}")
    else:
        print(f"  {name}: {100*d['first']:.1f}% vs {100*d['second']:.1f}% ({d['first_only']}/{d['second_only']}) "
              f"one-sided p={d['p_one_sided']:.4g} Holm {d.get('p_holm', d['p_one_sided']):.4g} n={d['n']}")


def main() -> None:
    rows = read_jsonl(RESULTS / "scored_R1.jsonl")
    blocks = {r["block"] for r in rows}
    load = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    L = {r["trial_id"]: r for r in rows if r["block"] == "L"}
    need_raw = blocks & {"LF", "LF2", "RV"}
    raw = {r["trial_id"]: r for r in read_jsonl(RESULTS / "raw_R1.jsonl")} if need_raw else {}
    res = {}

    def dead(r):
        if not r.get("syntax_ok"):
            return None
        return int(bool(DEAD.search(extract_code(raw[r["trial_id"]].get("text", ""))[0])))

    # ---------------- 5.1 wording
    if "LF" in blocks:
        targets = sorted({r["trial_id"].split("|")[2] for r in rows if r["block"] == "LF"})
        fam, lines = {"T-F1": [], "T-F2": [], "T-F3": []}, []
        for j in targets:
            pos_load = key(rows, "LF", lambda t: t.endswith(f"|{j}|load|pos"))
            neg_load = key(rows, "LF", lambda t: t.endswith(f"|{j}|load|neg"))
            pos_alone = key(rows, "LF", lambda t: t.endswith(f"|{j}|alone|pos"))
            neg_alone = key(rows, "U", lambda t: t.endswith(f"|{j}"))
            for name, A, B in (("T-F1", pos_load, neg_load), ("T-F2", pos_alone, neg_alone)):
                x, y = paired(rows, A, B, j)
                fam[name].append((x, y))
                lines.append({"test": name, "target": j, **per_line(name, x, y)})
            if j in ("M2", "M4"):
                pos_disp = key(rows, "LF", lambda t: t.endswith(f"|{j}|disp|pos"))
                hi = {tid.split("|")[1]: r for tid, r in L.items() if tid.endswith(f"|{j}|high")}
                x, y = paired(rows, pos_disp, hi, j)
                fam["T-F3"].append((x, y))
                lines.append({"test": "T-F3", "target": j, **per_line("T-F3", x, y)})
        tests = {k: cmh(v, lower_first=False) for k, v in fam.items()}
        family(tests, list(tests))
        # descriptive: dead code and pass rate by wording (M2, load)
        desc = {}
        for w in ("neg", "pos"):
            src = [r for r in rows if r["block"] == "LF" and r["trial_id"].endswith(f"|M2|load|{w}")]
            d = [x for x in map(dead, src) if x is not None]
            desc[f"M2_load_{w}"] = {"dead_code": int(sum(d)), "n_parsable": len(d)}
        for ctx in ("alone", "load", "disp"):
            for w in ("neg", "pos"):
                src = [r for r in rows if r["block"] == "LF" and f"|{ctx}|{w}" in r["trial_id"]]
                if src:
                    desc[f"pass_{ctx}_{w}"] = float(np.mean([r["pass"] for r in src]))
        res["wording"] = {"tests": tests, "per_target": lines, "descriptive": desc}
        print("===== 5.1 wording (target compliance, positive vs negative)")
        for q in lines:
            print(f"  {q['test']} {q['target']:4s} {100*q['first']:5.1f}% vs {100*q['second']:5.1f}%  "
                  f"({q['first_only']}/{q['second_only']}, p={q['mcnemar_p']:.4f}) n={q['n']}")
        for k, v in tests.items():
            show(k, v)
        print("  descriptive:", desc)

    # ---------------- 5.2 source rewrite
    if "LS" in blocks:
        strata, lines, side = [], [], {}
        for ind, src_pat in (("S5", "L|{t}|M4|high"), ("S6", "LG|{t}|S6>M4|high")):
            new = key(rows, "LS", lambda t: t.endswith(f"|{ind}>M4|rewrite"))
            srcb = src_pat.split("|")[0]
            old = key(rows, srcb, lambda t: t == src_pat.format(t=t.split("|")[1]))
            x, y = paired(rows, new, old, "M4")
            strata.append((x, y))
            lines.append({"context": ind, **per_line("rewrite_vs_original", x, y)})
            for name, m in (("rewrite", new), ("original", old)):
                v = [violated(r, ind) for r in m.values()]
                side[f"{ind}_{name}"] = {"inducer_comply": float(1 - np.mean([z for z in v if z is not None])),
                                         "pass": float(np.mean([r["pass"] for r in m.values()]))}
        t = {"T-S1": cmh(strata, lower_first=False)}
        res["source_rewrite"] = {"tests": t, "per_context": lines, "side": side}
        print("===== 5.2 source rewrite (M4 compliance, rewrite vs original)")
        for q in lines:
            print(f"  {q['context']} {100*q['first']:5.1f}% vs {100*q['second']:5.1f}% ({q['first_only']}/{q['second_only']}) n={q['n']}")
        show("T-S1", t["T-S1"])
        print("  side:", side)

    # ---------------- 5.3 second round
    if "RV" in blocks:
        rv = {r["trial_id"]: r for r in rows if r["block"] == "RV"}
        allr = {r["trial_id"]: r for r in rows}
        bases = sorted({tid.split("|", 1)[1].rsplit("|", 1)[0] for tid in rv})
        one, slf, tool, P = [], [], [], {"one": [], "self": [], "tool": []}
        tok = {"one": 0, "self": 0, "tool": 0}
        for b in bases:
            s = rv.get(f"RV|{b}|self")
            if s is None or b not in allr:
                continue
            t = rv.get(f"RV|{b}|tool", allr[b])
            for k, r in (("one", allr[b]), ("self", s), ("tool", t)):
                P[k].append(int(r["pass"]))
            one.append(int(allr[b]["comply_every"]))
            slf.append(int(s["comply_every"]))
            tool.append(int(t["comply_every"]))
            cost = lambda tid: sum(raw[tid].get(f, 0) or 0 for f in ("prompt_tokens", "answer_tokens", "reasoning_tokens"))
            tok["one"] += cost(b)
            tok["self"] += cost(b) + cost(f"RV|{b}|self")
            tok["tool"] += cost(b) + (cost(f"RV|{b}|tool") if f"RV|{b}|tool" in rv else 0)
        tests = {"T-V1": mcnemar_one(tool, one), "T-V2": mcnemar_one(slf, one), "T-V3": mcnemar_one(tool, slf)}
        family(tests, list(tests))
        passes = {}
        for a, b in (("tool", "one"), ("self", "one"), ("tool", "self")):
            q = per_line(f"{a}_vs_{b}", P[a], P[b])
            passes[f"{a}_vs_{b}"] = q
        # R2 single-shot on the same base trials (descriptive)
        r2 = {r["trial_id"]: r for r in read_jsonl(RESULTS / "scored_R2.jsonl")}
        same = [b for b in bases if b in r2]
        r2d = {"n": len(same), "comply_every": float(np.mean([r2[b]["comply_every"] for b in same])) if same else None,
               "pass": float(np.mean([r2[b]["pass"] for b in same])) if same else None}
        res["revision"] = {"tests": tests, "pass_two_sided": passes, "tokens_total": tok, "n": len(one),
                           "R2_single_shot_same_bases": r2d}
        print("===== 5.3 second round (comply_every)")
        for k, v in tests.items():
            show(k, v)
        for k, q in passes.items():
            print(f"  pass {k}: {100*q['first']:.1f}% vs {100*q['second']:.1f}% ({q['first_only']}/{q['second_only']}, two-sided p={q['mcnemar_p']:.4f})")
        print("  tokens:", tok, " R2 on same bases:", r2d)

    # ---------------- 5.4 irrelevant background
    if "LX" in blocks:
        strata, lines, recs = [], [], []
        for d in load:
            j = d["target"]
            hi = key(rows, "LX", lambda t: t.endswith(f"|{j}|high"))
            ne = key(rows, "LX", lambda t: t.endswith(f"|{j}|neutral"))
            x, y = paired(rows, hi, ne, j)
            strata.append((x, y))
            lines.append({"target": j, **per_line("high_vs_neutral", x, y)})
            for blk, src in (("LX", {**{f"{k}|high": r for k, r in hi.items()}, **{f"{k}|neutral": r for k, r in ne.items()}}),
                             ("L", {f"{tid.split('|')[1]}|{tid.split('|')[3]}": r for tid, r in L.items() if tid.split("|")[2] == j})):
                for k, r in src.items():
                    v = violated(r, j)
                    if v is not None:
                        t, arm = k.split("|")
                        recs.append({"task": t, "target": j, "high": int(arm == "high"), "rel": int(blk == "L"), "ok": 1 - v})
        t1 = cmh(strata, lower_first=True)
        df = pd.DataFrame(recs)
        df["cluster"] = df["task"] + "|" + df["target"]
        m = smf.gee("ok ~ C(target) + high * rel", groups="cluster", data=df, family=sm.families.Binomial(),
                    cov_struct=sm.cov_struct.Exchangeable()).fit()
        b, se = m.params["high:rel"], m.bse["high:rel"]
        t2 = {"coef_high_x_relevant": float(b), "se": float(se), "ci95": [float(b - 1.96 * se), float(b + 1.96 * se)],
              "p_one_sided": float(stats.norm.cdf(b / se))}
        tests = {"T-X1": t1, "T-X2": t2}
        family(tests, list(tests))
        res["irrelevant_background"] = {"tests": tests, "per_target": lines}
        print("===== 5.4 irrelevant background (compliance high vs neutral)")
        for q in lines:
            print(f"  {q['target']:4s} {100*q['first']:5.1f}% vs {100*q['second']:5.1f}% ({q['second_only']}/{q['first_only']}) n={q['n']}")
        show("T-X1", t1)
        print(f"  T-X2 high x relevant = {b:+.3f} (SE {se:.3f}) one-sided p={t2['p_one_sided']:.4g} Holm {t2['p_holm']:.4g}")

    # ---------------- 6.1 dead code, 500 pairs
    if "LF2" in blocks:
        neg, pos, comp_neg, comp_pos = [], [], [], []
        for r in rows:
            if r["block"] != "LF" or not r["trial_id"].endswith("|M2|load|neg"):
                continue
            t = r["trial_id"].split("|")[1]
            for rep in (1, 2, 3, 4, 5):
                sfx = "" if rep == 1 else f"|r{rep}"
                blk = "LF" if rep == 1 else "LF2"
                a = next((x for x in [_get(rows, f"{blk}|{t}|M2|load|neg{sfx}")] if x), None)
                b = next((x for x in [_get(rows, f"{blk}|{t}|M2|load|pos{sfx}")] if x), None)
                if a is None or b is None:
                    continue
                da, db = dead(a), dead(b)
                if da is not None and db is not None:
                    neg.append(da)
                    pos.append(db)
                va, vb = violated(a, "M2"), violated(b, "M2")
                if va is not None and vb is not None:
                    comp_pos.append(1 - vb)
                    comp_neg.append(1 - va)
        t4 = mcnemar_one(neg, pos)
        res["dead_code"] = {"T-F4": t4, "M2_compliance_pos_vs_neg": per_line("pos_vs_neg", comp_pos, comp_neg)}
        print("===== 6.1 dead code `while False/0:` (negative vs positive wording)")
        show("T-F4", t4)
        q = res["dead_code"]["M2_compliance_pos_vs_neg"]
        print(f"  M2 compliance pos {100*q['first']:.1f}% vs neg {100*q['second']:.1f}% ({q['first_only']}/{q['second_only']}) n={q['n']}")

    # ---------------- 6.2 HumanEval+
    if "LE" in blocks:
        strata, lines = [], []
        for d in load:
            j = d["target"]
            hi = key(rows, "LE", lambda t: t.endswith(f"|{j}|high"))
            ne = key(rows, "LE", lambda t: t.endswith(f"|{j}|neutral"))
            x, y = paired(rows, hi, ne, j)
            strata.append((x, y))
            lines.append({"target": j, **per_line("high_vs_neutral", x, y)})
        t = cmh(strata, lower_first=True)
        le = [r for r in rows if r["block"] == "LE"]
        res["humaneval"] = {"T-E1": t, "per_target": lines, "pass": float(np.mean([r["pass"] for r in le])),
                            "comply_every": float(np.mean([r["comply_every"] for r in le]))}
        print("===== 6.2 HumanEval+ (compliance high vs neutral)")
        for q in lines:
            print(f"  {q['target']:4s} {100*q['first']:5.1f}% vs {100*q['second']:5.1f}% ({q['second_only']}/{q['first_only']}) n={q['n']}")
        show("T-E1", t)

    (OUT / "tests_stage5.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


_IDX: dict = {}


def _get(rows, tid):
    if not _IDX:
        _IDX.update({r["trial_id"]: r for r in rows})
    return _IDX.get(tid)


if __name__ == "__main__":
    main()
