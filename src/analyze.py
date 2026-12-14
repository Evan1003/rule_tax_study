"""Every number, table and figure of the paper, regenerated from the scored data and the test outputs.

  python src/analyze.py   -> paper/generated/numbers.tex   (\\val{key} macros used in the text)
                             paper/generated/tab_*.tex      (tables)
                             paper/figures/*.pdf            (figures)
                             results/analysis.json          (the same numbers, machine readable)
Run after the test scripts (test_load, test_stage4, test_stage5, test_stage7); see README.
Effect sizes follow docs/followup_design.md 6.4: paired risk differences with Newcombe (1998, method 10) intervals,
pooled odds ratios with Mantel-Haenszel point estimates and Robins-Breslow-Greenland intervals.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy import stats  # noqa: E402
from statsmodels.stats.contingency_tables import StratifiedTable  # noqa: E402

from common import RESULTS, ROOT, extract_code, read_jsonl  # noqa: E402
from select_pairs import violated  # noqa: E402
from test_stage4 import holm  # noqa: E402

PAPER = ROOT / "paper"
GEN = PAPER / "generated"
FIG = PAPER / "figures"
OUT = RESULTS / "followup"
MODEL = {"R1": "GPT-5-mini (minimal)", "R2": "GPT-5-mini (medium)", "R3": "Qwen3-8B (non-thinking)",
         "R4": "Qwen3-8B (thinking)", "R5": "Claude Sonnet", "R6": "GPT-5-nano (minimal)"}
SHORT = {"R1": "GPT-5-mini min.", "R2": "GPT-5-mini med.", "R3": "Qwen3-8B", "R4": "Qwen3-8B think",
         "R5": "Claude Sonnet", "R6": "GPT-5-nano min."}
# reference palette (dataviz skill): slot 1 blue, slot 2 orange; text inks
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e5e5e5"
DEAD = re.compile(r"^\s*while\s+(False|0)\s*:", re.M)

V: dict[str, str] = {}  # \val{key} -> text
J: dict = {}            # machine-readable copy


def put(key: str, value, fmt: str | None = None) -> None:
    if isinstance(value, float) and fmt:
        text = format(value, fmt)
    else:
        text = str(value)
    V[key] = text
    J[key] = value


def pct(x: float) -> str:
    return f"{100 * x:.0f}"


def pct_vs(a: float, b: float) -> str:
    r"""Two percentages for the text, e.g. 70\% vs.\ 71\% (the macro carries its own % signs)."""
    return pct(a) + r"\% vs.\ " + pct(b) + r"\%"


def pct_list(vals) -> str:
    r"""Several already formatted percentages: 98\% / 42\% / 43\%."""
    return " / ".join(v + r"\%" for v in vals)


def pfmt(p: float) -> str:
    """p-value for the text: 2 significant digits, LaTeX scientific notation below 0.001."""
    if p >= 0.001:
        return f"{p:.3f}" if p < 0.1 else f"{p:.2f}"
    m, e = f"{p:.1e}".split("e")
    return f"{m}\\times10^{{{int(e)}}}"


# ------------------------------------------------------------------ statistics
def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def newcombe_paired(x: list[int], y: list[int], z: float = 1.959964) -> tuple[float, float, float]:
    """Difference mean(x) - mean(y) for paired 0/1 data, with Newcombe's (1998) method-10 interval."""
    n = len(x)
    a = sum(1 for p, q in zip(x, y) if p and q)
    b = sum(1 for p, q in zip(x, y) if p and not q)
    c = sum(1 for p, q in zip(x, y) if q and not p)
    d = n - a - b - c
    p1, p2 = (a + b) / n, (a + c) / n
    l1, u1 = wilson(a + b, n, z)
    l2, u2 = wilson(a + c, n, z)
    num = a * d - b * c
    den = math.sqrt((a + b) * (c + d) * (a + c) * (b + d)) if (a + b) * (c + d) * (a + c) * (b + d) else 0.0
    phi = 0.0 if den == 0 else (max(num - n / 2, 0) if num > 0 else num) / den
    dd = p1 - p2
    lo = dd - math.sqrt(max((p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2, 0))
    hi = dd + math.sqrt(max((p2 - l2) ** 2 - 2 * phi * (p2 - l2) * (u1 - p1) + (u1 - p1) ** 2, 0))
    return dd, lo, hi


def mcnemar(x, y, alternative="two-sided") -> tuple[int, int, float]:
    u = sum(1 for p, q in zip(x, y) if p and not q)
    v = sum(1 for p, q in zip(x, y) if q and not p)
    p = stats.binomtest(u, u + v, alternative=alternative).pvalue if u + v else 1.0
    return u, v, float(p)


def cmh(strata, first_lower: bool) -> dict:
    """Pooled OR of complying in the first arm vs the second (0.5 added to every cell, as in the test scripts)."""
    tabs = [np.array([[sum(x), len(x) - sum(x)], [sum(y), len(y) - sum(y)]], float) + 0.5 for x, y in strata if x]
    st = StratifiedTable(tabs)
    orr, p2 = st.oddsratio_pooled, st.test_null_odds(correction=False).pvalue
    p1 = p2 / 2 if (orr < 1) == first_lower else 1 - p2 / 2
    lo, hi = st.oddsratio_pooled_confint()
    return {"OR": float(orr), "lo": float(lo), "hi": float(hi), "p": float(p1)}


# ------------------------------------------------------------------ data
def load(reg: str) -> dict[str, dict]:
    path = RESULTS / f"scored_{reg}.jsonl"
    return {r["trial_id"]: r for r in read_jsonl(path)} if path.exists() else {}


def raw_text(reg: str, prefix: tuple[str, ...]) -> dict[str, str]:
    return {r["trial_id"]: r.get("text") or "" for r in read_jsonl(RESULTS / f"raw_{reg}.jsonl")
            if not r.get("error") and r["trial_id"].startswith(prefix)}


def imports_typing(code: str) -> bool:
    return bool(re.search(r"^\s*(from\s+typing\s+import|import\s+typing)\b", code, re.M))


# ------------------------------------------------------------------ sections
def setup(S) -> None:
    rows = []
    for g in ("R1", "R2", "R3", "R4", "R5", "R6"):
        s = S[g]
        a = [r for r in s.values() if r["block"] == "A"]
        rows.append((MODEL[g], len(s), f"{100 * np.mean([r['pass'] for r in a]):.0f}"))
        put(f"{g}-trials", f"{len(s):,}")
        put(f"{g}-pass0", pct(np.mean([r["pass"] for r in a])))
    total = sum(len(S[g]) for g in S)
    put("trials-total", f"{total:,}")
    put("trials-total-k", f"{total / 1000:.0f}")
    lines = [r"\begin{tabular}{lrr}", r"\toprule", r"Model (reasoning setting) & Trials & Pass@1, no rules (\%) \\", r"\midrule"]
    lines += [f"{m} & {n:,} & {p} \\\\" for m, n, p in rows]
    lines += [r"\midrule", f"Total & {total:,} & \\\\", r"\bottomrule", r"\end{tabular}"]
    (GEN / "tab_models.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def rule_tax(S) -> None:
    """Paired correctness, no rules (block A) vs 30 rules (block D) and vs 15 rules (C mix, F irrelevant)."""
    lines = [r"\begin{tabular}{lcccc}", r"\toprule",
             r"Model & No rules & 15 task rules & 15 irrelevant rules & 30 task rules \\", r"\midrule"]
    for g in ("R1", "R2", "R3", "R4", "R5", "R6"):
        s = S[g]
        A = {r["task_id"]: r for r in s.values() if r["block"] == "A"}
        cells = [pct(np.mean([r["pass"] for r in A.values()]))]
        for key, pred in (("mix15", lambda r: r["block"] == "C" and r["n"] == 15 and r["comp"] == "mix"),
                          ("irr15", lambda r: r["block"] == "F"),
                          ("all30", lambda r: r["block"] == "D")):
            rr = [r for r in s.values() if pred(r) and r.get("lang", "en") == "en" and r["task_id"] in A]
            if not rr:
                cells.append("--")
                continue
            x = [int(r["pass"]) for r in rr]
            y = [int(A[r["task_id"]]["pass"]) for r in rr]
            d, lo, hi = newcombe_paired(x, y)
            lost, gained, p = mcnemar(y, x)
            put(f"{g}-tax-{key}-pass", pct(np.mean(x)))
            put(f"{g}-tax-{key}-diff", f"{100 * d:+.0f}")
            put(f"{g}-tax-{key}-ci", f"[{100 * lo:+.1f}, {100 * hi:+.1f}]")  # one decimal: avoids "-0"
            put(f"{g}-tax-{key}-lostgained", f"{lost}/{gained}")
            put(f"{g}-tax-{key}-p", pfmt(p))
            star = "$^{*}$" if p < 0.05 else ""
            cells.append(f"{100 * np.mean(x):.0f} ({100 * d:+.0f}){star}")
        lines.append(f"{SHORT[g]} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (GEN / "tab_tax.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def infeasible_tasks() -> set[str]:
    """MBPP+ tasks for which no fully compliant passing witness was found (feasibility check)."""
    feas = [json.loads(l) for l in (RESULTS / "feasibility.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    ok = {x["task_id"] for x in feas if x["feasible"]}
    return {x["task_id"] for x in feas} - ok


def _stage3_strata(s, blk, load_design, skip_tasks=frozenset()):
    strata, per = [], []
    for d in load_design:
        j = d["target"]
        hi = {tid.split("|")[1]: r for tid, r in s.items() if r["block"] == blk and tid.endswith(f"|{j}|high")}
        ne = {tid.split("|")[1]: r for tid, r in s.items() if r["block"] == blk and tid.endswith(f"|{j}|neutral")}
        x, y = [], []
        for t in hi:
            if t in skip_tasks:
                continue
            if t in ne and violated(hi[t], j) is not None and violated(ne[t], j) is not None:
                x.append(1 - violated(hi[t], j))
                y.append(1 - violated(ne[t], j))
        strata.append((x, y))
        u, v, p = mcnemar(x, y)
        per.append({"target": j, "inducer": d["high"], "neutral": d["neutral"], "high": float(np.mean(x)) if x else float("nan"),
                    "neu": float(np.mean(y)) if y else float("nan"), "n": len(x), "high_only": u, "neu_only": v, "p": p})
    return strata, per


def displacement(S, load_design) -> dict:
    """Stage-3 design (high vs neutral inducer) per model and per block (L, LE, LX, LR = replication over time)."""
    out = {}
    for g, blk in (("R1", "L"), ("R2", "L"), ("R3", "L"), ("R5", "L"), ("R6", "L"), ("R1", "LE"), ("R1", "LX"),
                   ("R1", "LR")):
        s = S[g]
        if not any(r["block"] == blk for r in s.values()):
            continue
        strata, per = _stage3_strata(s, blk, load_design)
        res = cmh(strata, first_lower=True)
        allx = [a for x, _ in strata for a in x]
        ally = [b for _, y in strata for b in y]
        res.update({"high": float(np.mean(allx)), "neu": float(np.mean(ally)), "per": per})
        # paired sensitivity analysis: exact sign test on all discordant (task, target) pairs, one-sided
        nu = sum(q["neu_only"] for q in per)
        hu = sum(q["high_only"] for q in per)
        res["paired_p"] = float(stats.binomtest(hu, nu + hu, alternative="less").pvalue) if nu + hu else 1.0
        res["disc"] = f"{nu}/{hu}"
        # targets whose two arms never differ (no information about displacement)
        res["n_ceiling"] = sum(1 for q in per if q["neu_only"] + q["high_only"] == 0)
        res["n_targets"] = len(per)
        res["n_sig"] = sum(1 for q in per if q["p"] < 0.05)
        out[f"{g}-{blk}"] = res
    # sensitivity: drop the tasks whose joint satisfiability was not shown
    bad = infeasible_tasks()
    put("infeasible-tasks", ", ".join(sorted(bad)))
    strata, _ = _stage3_strata(S["R1"], "L", load_design, frozenset(bad))
    r98 = cmh(strata, first_lower=True)
    put("R1-L-OR-feasible", f"{r98['OR']:.2f}")
    put("R1-L-p-feasible", pfmt(r98["p"]))
    # sensitivity: drop pairs where either arm does not parse (written by test_load.py --parsable-only)
    pp = OUT / "tests_load_parsable.json"
    if pp.exists():
        q = json.loads(pp.read_text(encoding="utf-8"))["R1"]
        put("R1-L-OR-parsable", f"{q['pooled_OR_comply_high_vs_neutral']:.2f}")
        put("R1-L-p-parsable", pfmt(q["p_one_sided"]))
    # Holm families as pre-registered
    fam = {("R1-L", "R2-L"): "stage3", ("R3-L", "R5-L", "R6-L"): "crossmodel"}
    for keys in fam:
        ks = [k for k in keys if k in out]
        for k, a in zip(ks, holm([out[k]["p"] for k in ks])):
            out[k]["p_holm"] = a
    for k, r in out.items():
        r.setdefault("p_holm", r["p"])
        put(f"{k}-OR", f"{r['OR']:.2f}")
        put(f"{k}-ORci", f"[{r['lo']:.2f}, {r['hi']:.2f}]")
        put(f"{k}-p", pfmt(r["p"]))
        put(f"{k}-pholm", pfmt(r["p_holm"]))
        put(f"{k}-high", pct(r["high"]))
        put(f"{k}-neu", pct(r["neu"]))
        put(f"{k}-paired-p", pfmt(r["paired_p"]))
        put(f"{k}-disc-all", r["disc"])
        put(f"{k}-nceiling", r["n_ceiling"])
        put(f"{k}-ntargets", r["n_targets"])
        put(f"{k}-nsig", r["n_sig"])
        for q in r["per"]:
            put(f"{k}-{q['target']}-high", pct(q["high"]))
            put(f"{k}-{q['target']}-neu", pct(q["neu"]))
            put(f"{k}-{q['target']}-disc", f"{q['neu_only']}/{q['high_only']}")
    return out


def fig_displacement(disp, load_design) -> None:
    panels = [k for k in ("R1-L", "R6-L", "R3-L", "R2-L", "R5-L") if k in disp]
    targets = [d["target"] for d in load_design]
    labels = [f"{d['target']}  (by {d['high']})" for d in load_design]
    fig, axes = plt.subplots(1, len(panels), figsize=(1.75 * len(panels) + 1.2, 3.1), sharey=True)
    for ax, k in zip(np.atleast_1d(axes), panels):
        per = {q["target"]: q for q in disp[k]["per"]}
        ys = np.arange(len(targets))[::-1]
        for yy, j in zip(ys, targets):
            q = per[j]
            ax.plot([100 * q["high"], 100 * q["neu"]], [yy, yy], color=GRID, lw=2, zorder=1)
            ax.scatter(100 * q["neu"], yy, s=26, color=BLUE, zorder=3, edgecolor="white", linewidth=1)
            ax.scatter(100 * q["high"], yy, s=26, color=ORANGE, zorder=3, edgecolor="white", linewidth=1)
        g = k.split("-")[0]
        ax.set_title(f"{SHORT[g]}\nOR {disp[k]['OR']:.2f}", fontsize=8, color=INK)
        ax.set_xlim(35, 103)
        ax.set_xticks([50, 75, 100])
        ax.tick_params(labelsize=7, colors=INK2, length=0)
        ax.grid(axis="x", color=GRID, lw=0.6)
        for sp in ax.spines.values():
            sp.set_visible(False)
    ax0 = np.atleast_1d(axes)[0]
    ax0.set_yticks(np.arange(len(targets))[::-1])
    ax0.set_yticklabels(labels, fontsize=7, color=INK)
    fig.supxlabel("Compliance with the target rule (%)", fontsize=8, color=INK)
    h1 = plt.Line2D([], [], marker="o", ls="", color=BLUE, label="neutral co-rule")
    h2 = plt.Line2D([], [], marker="o", ls="", color=ORANGE, label="displacing co-rule")
    fig.legend(handles=[h2, h1], loc="upper center", ncol=2, fontsize=7, frameon=False, bbox_to_anchor=(0.55, 1.04))
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.subplots_adjust(wspace=0.18)
    fig.savefig(FIG / "displacement.pdf", bbox_inches="tight")
    plt.close(fig)


def mechanism(S) -> None:
    """`import typing`: the habit behind the strongest displacement (S5/S6 annotations -> M4 no imports)."""
    for g in ("R1", "R3", "R6"):
        s = S[g]
        pref = ("A|", "U|", "P|", "L|", "LE|")
        txt = raw_text(g, pref)
        code = {k: extract_code(v)[0] for k, v in txt.items()}
        def rate(ids):
            ids = [i for i in ids if i in code]
            return (float(np.mean([imports_typing(code[i]) for i in ids])), len(ids)) if ids else (float("nan"), 0)
        groups = {
            "none": [t for t, r in s.items() if r["block"] == "A"],
            "S5alone": [t for t in s if t.startswith("U|") and t.endswith("|S5")],
            "M4alone": [t for t in s if t.startswith("U|") and t.endswith("|M4")],
            "S5M4": [t for t in s if t.startswith("P|") and t.endswith("|M4+S5")],
        }
        for k, ids in groups.items():
            r, n = rate(ids)
            if n:
                put(f"{g}-typing-{k}", pct(r))
        viol = [t for t, r in s.items() if r["block"] in ("L", "LE") and t.endswith("|M4|high") and violated(r, "M4")]
        if viol:
            put(f"{g}-M4viol-typing", pct(np.mean([imports_typing(code[t]) for t in viol])))
            put(f"{g}-M4viol-n", len(viol))


def dead_code(S) -> None:
    s = S["R1"]
    txt = raw_text("R1", ("A|", "B|", "C|", "D|", "E|", "F|", "G|", "H|", "U|", "P|", "L|"))
    asked, not_asked = [0, 0], [0, 0]
    m2_viol, m2_dead = 0, 0
    for t, r in s.items():
        if t not in txt or not r["syntax_ok"]:
            continue
        dd = bool(DEAD.search(extract_code(txt[t])[0]))
        box = asked if "M2" in r["rules"] else not_asked
        box[0] += dd
        box[1] += 1
        if "M2" in r["rules"] and violated(r, "M2"):
            m2_viol += 1
            m2_dead += dd
    put("dead-asked", f"{asked[0]}/{asked[1]:,}")
    put("dead-notasked", f"{not_asked[0]}/{not_asked[1]:,}")
    put("dead-share-of-M2viol", pct(m2_dead / m2_viol))


def from_tests() -> None:
    """Numbers of the stage 4, 5 and 7 tests (written by the test scripts)."""
    s4 = json.loads((OUT / "tests_stage4.json").read_text(encoding="utf-8"))
    iv = s4["intervention"]["tests"]
    for k, v in iv.items():
        put(f"{k}-OR", f"{v['OR']:.2f}")
        put(f"{k}-p", pfmt(v["p_one_sided"]))
        put(f"{k}-pholm", pfmt(v["p_holm"]))
    put("T-D-coef", f"{s4['dose']['coef_high_x_k']:+.3f}")
    put("T-D-p", pfmt(s4["dose"]["p_one_sided"]))
    g = s4["generalization"]
    put("T-G1-OR", f"{g['T-G1']['OR']:.2f}")
    put("T-G1-p", pfmt(g["T-G1"]["p_one_sided"]))
    put("T-G1-pholm", pfmt(g["T-G1"]["p_holm"]))
    put("T-G2-rho", f"{g['T-G2']['rho']:.2f}")
    put("T-G2-p", pfmt(g["T-G2"]["p_one_sided"]))
    put("T-G-npairs", g["T-G2"]["n_pairs"])
    k25 = s4["R2_k25"]
    put("T-D2-OR", f"{k25['T-D2']['OR']:.2f}")
    put("T-D2-p", pfmt(k25["T-D2"]["p_one_sided"]))
    for k, q in k25["per_target"].items():
        put(f"R2-{k.replace('|', '-')}-high", pct(q["first"]))
        put(f"R2-{k.replace('|', '-')}-neu", pct(q["second"]))

    s5 = json.loads((OUT / "tests_stage5.json").read_text(encoding="utf-8"))
    for k, v in s5["wording"]["tests"].items():
        put(f"{k}-OR", f"{v['OR']:.2f}")
        put(f"{k}-p", pfmt(v["p_one_sided"]))
    put("T-S1-OR", f"{s5['source_rewrite']['tests']['T-S1']['OR']:.2f}")
    put("T-S1-p", pfmt(s5["source_rewrite"]["tests"]["T-S1"]["p_one_sided"]))
    rv = s5["revision"]
    for k, v in rv["tests"].items():
        put(f"{k}-first", pct(v["first"]))
        put(f"{k}-second", pct(v["second"]))
        put(f"{k}-disc", f"{v['first_only']}/{v['second_only']}")
        put(f"{k}-p", pfmt(v["p_one_sided"]))
        put(f"{k}-pholm", pfmt(v["p_holm"]))
    tok = rv["tokens_total"]
    put("RV-tok-self", f"{tok['self'] / tok['one']:.1f}")
    put("RV-tok-tool", f"{tok['tool'] / tok['one']:.1f}")
    for k, q in rv["pass_two_sided"].items():
        put(f"RV-pass-{k}", pct_vs(q["first"], q["second"]))
    put("RV-R2-comply", pct(rv["R2_single_shot_same_bases"]["comply_every"]))
    put("RV-R2-pass", pct(rv["R2_single_shot_same_bases"]["pass"]))
    lx = s5["irrelevant_background"]["tests"]
    put("T-X1-OR", f"{lx['T-X1']['OR']:.2f}")
    put("T-X1-p", pfmt(lx["T-X1"]["p_one_sided"]))
    put("T-X2-coef", f"{lx['T-X2']['coef_high_x_relevant']:+.2f}")
    put("T-X2-p", pfmt(lx["T-X2"]["p_one_sided"]))
    dc = s5["dead_code"]
    put("T-F4-neg", f"{dc['T-F4']['first_only'] + 0}")
    put("T-F4-npairs", dc["T-F4"]["n"])
    put("T-F4-negrate", f"{100 * dc['T-F4']['first']:.1f}")
    put("T-F4-posrate", f"{100 * dc['T-F4']['second']:.1f}")
    put("T-F4-p", pfmt(dc["T-F4"]["p_one_sided"]))
    q = dc["M2_compliance_pos_vs_neg"]
    put("LF2-M2-pos", pct(q["first"]))
    put("LF2-M2-neg", pct(q["second"]))
    for q in s5["wording"]["per_target"]:
        put(f"LF-{q['test']}-{q['target']}", f"{pct(q['first'])}/{pct(q['second'])}")
    put("LF-M2-dead-neg", s5["wording"]["descriptive"]["M2_load_neg"]["dead_code"])

    p7 = OUT / "tests_stage7.json"
    if p7.exists():
        s7 = json.loads(p7.read_text(encoding="utf-8"))
        if "word_priming" in s7:
            for k, v in s7["word_priming"]["tests"].items():
                put(f"{k}-OR", f"{v['OR']:.2f}")
                put(f"{k}-ORci", f"[{v['lo'] if 'lo' in v else v['ci95'][0]:.2f}, {v['hi'] if 'hi' in v else v['ci95'][1]:.2f}]")
                put(f"{k}-p", pfmt(v["p_one_sided"]))
                put(f"{k}-pholm", pfmt(v["p_holm"]))
            for q in s7["word_priming"]["per_stratum"]:
                key = f"LW-{q['rule']}-{q['context']}"
                put(f"{key}-comply", pct_list(pct(q[f"comply_clean_vs_neg"]["second"]) if w == "neg" else
                                              pct(q[f"comply_{w}_vs_neg"]["first"]) for w in ("neg", "trig", "clean")))
                put(f"{key}-construct", pct_list(pct(q[f"construct_rate_{w}"]) for w in ("neg", "trig", "clean")))
        if "qwen_revision" in s7:
            for k, v in s7["qwen_revision"]["tests"].items():
                put(f"{k}-first", pct(v["first"]))
                put(f"{k}-second", pct(v["second"]))
                put(f"{k}-disc", f"{v['first_only']}/{v['second_only']}")
                put(f"{k}-p", pfmt(v["p_one_sided"]))
                put(f"{k}-pholm", pfmt(v["p_holm"]))
            put("RQ-n", s7["qwen_revision"]["n"])
            tok = s7["qwen_revision"]["tokens_total"]
            put("RQ-tok-self", f"{tok['self'] / tok['one']:.1f}")
            put("RQ-tok-tool", f"{tok['tool'] / tok['one']:.1f}")
            for k, q in s7["qwen_revision"]["pass_two_sided"].items():
                put(f"RQ-pass-{k}", pct_vs(q["first"], q["second"]))
                put(f"RQ-pass-{k}-p", pfmt(q["mcnemar_p"]))
            for k, v in s7["qwen_revision"]["displacement_after_repair"].items():
                put("RQ-gap-" + k.replace("|", "-"), pct(v))
        if "dose_curve" in s7:
            t3 = s7["dose_curve"]["T-D3"]
            put("T-D3-coef", f"{t3['coef_high_x_mid']:+.2f}")
            put("T-D3-p", pfmt(t3["p_one_sided"]))


def repair_displacement(S, load_design) -> None:
    """Descriptive: block-L displacement (high vs neutral co-rule) after the second round (RV on R1, RQ on R3).
    For tool feedback, outputs without violations were not re-prompted, so the first-round output stands."""
    for g, pre in (("R1", "RV"), ("R3", "RQ")):
        s = S[g]
        if not any(t.startswith(pre + "|") for t in s):
            continue
        for kind in ("one", "self", "tool"):
            strata = []
            for d in load_design:
                j = d["target"]
                x, y = [], []
                for t in {tid.split("|")[1] for tid in s if s[tid]["block"] == "L" and f"|{j}|" in tid}:
                    pair = []
                    for arm in ("high", "neutral"):
                        b = f"L|{t}|{j}|{arm}"
                        r = s.get(b) if kind == "one" else s.get(f"{pre}|{b}|{kind}", s.get(b) if kind == "tool" else None)
                        pair.append(None if r is None else violated(r, j))
                    if None not in pair:
                        x.append(1 - pair[0])
                        y.append(1 - pair[1])
                strata.append((x, y))
            res = cmh(strata, first_lower=True)
            hi = np.mean([a for x, _ in strata for a in x])
            ne = np.mean([b for _, y in strata for b in y])
            put(f"{g}-repair-{kind}-OR", f"{res['OR']:.2f}")
            put(f"{g}-repair-{kind}-gap", f"{100 * (ne - hi):.1f}")
            put(f"{g}-repair-{kind}-p", pfmt(res["p"]))


def second_round_damage(S) -> None:
    """Descriptive: unparsable second-round outputs (R3) and new target violations created by the repair turn."""
    for g, pre in (("R1", "RV"), ("R3", "RQ")):
        s = S[g]
        for kind in ("self", "tool"):
            ids = [t for t in s if t.startswith(pre + "|") and t.endswith("|" + kind)]
            if not ids:
                continue
            bases = [t.split("|", 1)[1].rsplit("|", 1)[0] for t in ids]
            put(f"{g}-{kind}-unparsable", f"{sum(not s[t]['syntax_ok'] and not s[t]['timeout'] for t in ids)}/{len(ids):,}")
            put(f"{g}-{kind}-base-unparsable", f"{sum(not s[b]['syntax_ok'] and not s[b]['timeout'] for b in bases)}/{len(ids):,}")
            lost = [(t, b) for t, b in zip(ids, bases) if s[b]["pass"] and not s[t]["pass"]]
            put(f"{g}-{kind}-lost", len(lost))
            put(f"{g}-{kind}-lost-unparsable", sum(not s[t]["syntax_ok"] for t, _ in lost))
        # repair-induced displacement: block-L S4 (inducer M10, "add a helper function") after tool feedback
        hi = [t for t in s if s[t]["block"] == "L" and t.endswith("|S4|high") and f"{pre}|{t}|tool" in s]
        new = [t for t in hi if not violated(s[t], "S4") and violated(s[f"{pre}|{t}|tool"], "S4") and s[f"{pre}|{t}|tool"]["syntax_ok"]]
        put(f"{g}-S4-repair-new", len(new))
        put(f"{g}-S4-repair-n", len(hi))


def fig_dose(S) -> None:
    s = S["R1"]
    recs = defaultdict(lambda: defaultdict(dict))
    for tid, r in s.items():
        p = tid.split("|")
        if r["block"] == "L":
            t, j, arm, k = p[1], p[2], p[3], 13
        elif r["block"] in ("LD", "LD2"):
            t, j, k, arm = p[1], p[2], int(p[3][1:]), p[4]
        else:
            continue
        if j in ("M2", "M4") and violated(r, j) is not None:
            recs[(j, k)][t][arm] = 1 - violated(r, j)
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.4), sharey=True)
    for ax, j in zip(axes, ("M2", "M4")):
        ks = sorted(k for jj, k in recs if jj == j)
        mid, lo, hi = [], [], []
        for k in ks:
            pairs = [(v["neutral"], v["high"]) for v in recs[(j, k)].values() if "neutral" in v and "high" in v]
            d, l, h = newcombe_paired([a for a, _ in pairs], [b for _, b in pairs])
            mid.append(100 * d)
            lo.append(100 * l)
            hi.append(100 * h)
            put(f"dose-{j}-k{k}", f"{100 * d:+.0f}")
            put(f"dose-{j}-k{k}-neu", pct(np.mean([a for a, _ in pairs])))
            put(f"dose-{j}-k{k}-high", pct(np.mean([b for _, b in pairs])))
        ax.axhline(0, color=INK2, lw=0.6)
        ax.fill_between(ks, lo, hi, color=ORANGE, alpha=0.15, lw=0)
        ax.plot(ks, mid, color=ORANGE, lw=2, marker="o", ms=4)
        ax.set_title(f"target {j}", fontsize=8, color=INK)
        ax.set_xticks(ks)
        ax.tick_params(labelsize=7, colors=INK2, length=0)
        ax.grid(axis="y", color=GRID, lw=0.6)
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_xlabel("background rules k", fontsize=8, color=INK)
    axes[0].set_ylabel("displacement (pp)\nneutral - displacing", fontsize=8, color=INK)
    fig.tight_layout()
    fig.savefig(FIG / "dose.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_repair() -> None:
    p5 = json.loads((OUT / "tests_stage5.json").read_text(encoding="utf-8"))["revision"]["tests"]
    p7p = OUT / "tests_stage7.json"
    p7 = json.loads(p7p.read_text(encoding="utf-8")).get("qwen_revision", {}).get("tests") if p7p.exists() else None
    groups = [("GPT-5-mini min.", p5)] + ([("Qwen3-8B", p7)] if p7 else [])
    fig, ax = plt.subplots(figsize=(3.6, 2.4))
    w = 0.26
    for gi, (name, t) in enumerate(groups):
        vals = [t["T-V1" if "T-V1" in t else "T-Q1"]["second"], t["T-V2" if "T-V2" in t else "T-Q2"]["first"],
                t["T-V1" if "T-V1" in t else "T-Q1"]["first"]]
        for i, (v, c, lab) in enumerate(zip(vals, ("#9c9c9c", BLUE, ORANGE), ("one shot", "self-check", "checker feedback"))):
            x = gi + (i - 1) * (w + 0.02)
            ax.bar(x, 100 * v, width=w, color=c, label=lab if gi == 0 else None)
            ax.text(x, 100 * v + 1.5, f"{100 * v:.0f}", ha="center", fontsize=7, color=INK)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels([g for g, _ in groups], fontsize=8, color=INK)
    ax.set_ylabel("all asked rules followed (%)", fontsize=8, color=INK)
    ax.set_ylim(0, 100)
    ax.tick_params(labelsize=7, colors=INK2, length=0)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.legend(fontsize=7, frameon=False, loc="lower center", ncol=3, bbox_to_anchor=(0.5, 1.0))
    ax.set_ylim(0, 105)
    fig.tight_layout()
    fig.savefig(FIG / "repair.pdf", bbox_inches="tight")
    plt.close(fig)


def all_tests(disp) -> None:
    """Appendix table: every pre-registered confirmatory test, in the order it was registered."""
    rows = []  # (family, test, claim, effect, p, p_holm)
    disagree = set()  # significant in the mixed model only

    def add(fam, test, claim, effect, p, ph):
        rows.append((fam, test, claim, effect, p, ph))

    m = json.loads((RESULTS / "tests_main.json").read_text(encoding="utf-8"))
    claims = {"H1": "pass rate falls with $n$", "H2": "semantic rules cost more than surface rules",
              "H3": "all-comply below product of single-rule rates", "H4": "first-tercile rules complied more",
              "H5": "reasoning flattens compliance decay", "H6a": "M3 lowers M2", "H6b": "M11 lowers M9",
              "H6c": "M4 lowers M2"}
    for r in m["tests"]:
        base = r["test"].split("-")[0]
        if "bayes_mean" in r and r["bayes_sd"] < 1e-6:
            # the variational fit collapsed (posterior SD ~ 0) and its mean changes between runs: report the robust GLM only
            eff = f"VB did not converge; robust $\\beta={r['robust_coef']:+.3f}$, $p={pfmt(r['robust_p_one_sided'])}$"
        elif "bayes_mean" in r:
            eff = f"$\\beta={r['bayes_mean']:+.3f}$; robust $p={pfmt(r['robust_p_one_sided'])}$"
        elif "obs" in r:
            eff = f"{100 * r['obs']:.1f}\\% vs {100 * r['pred']:.1f}\\%"
        else:
            eff = f"OR {r['OR']:.2f}" if r.get("OR") is not None else "--"
        # research_design.md 7: a mixed-model claim also needs the cluster-robust GLM to agree (one-sided p < 0.05)
        if r.get("robust_p_one_sided", 0.0) >= 0.05:
            disagree.add(r["test"])
        add("Main (R1--R4)", r["test"], claims[base], eff, r["p_one_sided"], r["p_holm"])
        put(f"{r['test']}-p", pfmt(r["p_one_sided"]))
        put(f"{r['test']}-pholm", pfmt(r["p_holm"]))
        if "robust_p_one_sided" in r:
            put(f"{r['test']}-probust", pfmt(r["robust_p_one_sided"]))
            if r["bayes_sd"] >= 1e-6:
                put(f"{r['test']}-beta", f"{r['bayes_mean']:+.3f}")
        if "obs" in r:
            put(f"{r['test']}-obs", f"{100 * r['obs']:.1f}")
            put(f"{r['test']}-pred", f"{100 * r['pred']:.1f}")
        if r.get("OR") is not None:
            put(f"{r['test']}-OR", f"{r['OR']:.2f}")
    t = json.loads((OUT / "tests.json").read_text(encoding="utf-8"))
    for h in t["holm"]:
        put(f"stage2-{h['test']}-{h['regime']}-p", pfmt(h["p"]))
        r = t[h["regime"]][h["test"]]
        if h["test"] == "T1":  # mean compliance drop D (pair vs alone), predicted vs matched control pairs
            eff = (f"mean drop {100 * r['mean_D_predicted']:+.1f} vs {100 * r['mean_D_control']:+.1f} pts"
                   f" ({r['n_matched']} pairs)")
        else:
            eff = f"Spearman $\\rho={r['rho']:.2f}$"
        add("Pairs (stage 2)", f"{h['test']}-{h['regime']}",
            "predicted pairs displace more" if h["test"] == "T1" else "$V$ correlates with displacement", eff, h["p"], h["p_holm"])
    for k, test in (("R1-L", "T-L1 R1"), ("R2-L", "T-L1 R2"), ("R3-L", "T-X R3"), ("R5-L", "T-X R5"), ("R6-L", "T-N1 R6"),
                    ("R1-LE", "T-E1"), ("R1-LX", "T-X1"), ("R1-LR", "T-R")):
        if k in disp:
            fam = {"R1-L": "Load (stage 3)", "R2-L": "Load (stage 3)", "R1-LE": "HumanEval+ (6.2)", "R1-LX": "Irrelevant bg. (5.4)",
                   "R1-LR": "Over time (4.6)"}.get(k, "Cross-model (4.2, 6.3)")
            d = disp[k]
            add(fam, test, "displacing co-rule lowers target compliance", f"OR {d['OR']:.2f} [{d['lo']:.2f}, {d['hi']:.2f}]",
                d["p"], d["p_holm"])
    s4 = json.loads((OUT / "tests_stage4.json").read_text(encoding="utf-8"))
    for k, v in s4["intervention"]["tests"].items():
        claim = {"T-H1": "naming the interaction helps", "T-H2": "generic reminder helps", "T-H3": "naming beats generic"}[k]
        add("Intervention (4.3)", k, claim, f"OR {v['OR']:.2f}", v["p_one_sided"], v.get("p_holm", v["p_one_sided"]))
    add("Dose (4.4)", "T-D", "displacement grows with $k$", f"$\\beta={s4['dose']['coef_high_x_k']:+.3f}$", s4["dose"]["p_one_sided"], s4["dose"]["p_one_sided"])
    g = s4["generalization"]
    add("New pairs (4.5)", "T-G1", "13 new pairs displace", f"OR {g['T-G1']['OR']:.2f}", g["T-G1"]["p_one_sided"], g["T-G1"]["p_holm"])
    add("New pairs (4.5)", "T-G2", "$\\Delta V$ predicts size", f"$\\rho={g['T-G2']['rho']:.2f}$", g["T-G2"]["p_one_sided"], g["T-G2"]["p_holm"])
    add("Reasoning (4.7)", "T-D2", "R2 displaces at $k=25$", f"OR {s4['R2_k25']['T-D2']['OR']:.2f}", s4["R2_k25"]["T-D2"]["p_one_sided"], s4["R2_k25"]["T-D2"]["p_one_sided"])
    s5 = json.loads((OUT / "tests_stage5.json").read_text(encoding="utf-8"))
    for k, v in s5["wording"]["tests"].items():
        add("Wording (5.1)", k, {"T-F1": "positive wording, under load", "T-F2": "positive wording, alone",
                                 "T-F3": "positive wording, displacement"}[k] + " complies more",
            f"OR {v['OR']:.2f}", v["p_one_sided"], v.get("p_holm", v["p_one_sided"]))
    v = s5["source_rewrite"]["tests"]["T-S1"]
    add("Source rewrite (5.2)", "T-S1", "rewriting S5/S6 helps M4", f"OR {v['OR']:.2f}", v["p_one_sided"], v.get("p_holm", v["p_one_sided"]))
    for k, v in s5["revision"]["tests"].items():
        add("Second round (5.3)", k, {"T-V1": "checker feedback $>$ one shot", "T-V2": "self-check $>$ one shot",
                                      "T-V3": "checker feedback $>$ self-check"}[k],
            f"{100 * v['first']:.1f}\\% vs {100 * v['second']:.1f}\\%", v["p_one_sided"], v["p_holm"])
    v = s5["irrelevant_background"]["tests"]["T-X2"]
    add("Irrelevant bg. (5.4)", "T-X2", "relevant background displaces more", f"$\\beta={v['coef_high_x_relevant']:+.2f}$", v["p_one_sided"], v["p_holm"])
    v = s5["dead_code"]["T-F4"]
    add("Dead code (6.1)", "T-F4", "negative wording yields \\texttt{while False}", f"{v['first_only']} vs {v['second_only']} pairs", v["p_one_sided"], v["p_one_sided"])
    p7 = OUT / "tests_stage7.json"
    if p7.exists():
        s7 = json.loads(p7.read_text(encoding="utf-8"))
        for k, v in s7.get("word_priming", {}).get("tests", {}).items():
            add("Trigger words (7.1)", k, {"T-W1": "dropping trigger word raises compliance",
                                           "T-W2": "dropping trigger word removes construct"}[k], f"OR {v['OR']:.2f}", v["p_one_sided"], v.get("p_holm", v["p_one_sided"]))
        for k, v in s7.get("qwen_revision", {}).get("tests", {}).items():
            add("Second round, Qwen (7.2)", k, {"T-Q1": "checker feedback $>$ one shot", "T-Q2": "self-check $>$ one shot",
                                                "T-Q3": "checker feedback $>$ self-check"}[k],
                f"{100 * v['first']:.1f}\\% vs {100 * v['second']:.1f}\\%", v["p_one_sided"], v["p_holm"])
        if "dose_curve" in s7:
            v = s7["dose_curve"]["T-D3"]
            add("Dose points (7.3)", "T-D3", "mid load displaces more than $k=2$", f"$\\beta={v['coef_high_x_mid']:+.2f}$", v["p_one_sided"], v["p_one_sided"])
    lx = s5["irrelevant_background"]["tests"]["T-X1"]["p_holm"]  # T-X1 is Holm-corrected with T-X2
    rows = [(f, t, c, e, p, lx if t == "T-X1" else ph) for f, t, c, e, p, ph in rows]
    n_ok = sum(1 for r in rows if r[5] < 0.05 and r[1] not in disagree)
    put("tests-n", len(rows))
    put("tests-supported", n_ok)
    # stricter alternative: one Holm correction over every test in the table
    glob = holm([r[4] for r in rows])
    put("tests-supported-global", sum(1 for r, a in zip(rows, glob) if a < 0.05 and r[1] not in disagree))
    lost = [r[1] for r, a in zip(rows, glob) if r[5] < 0.05 and r[1] not in disagree and a >= 0.05]
    put("tests-lost-global", ", ".join(lost) if lost else "none")
    lines = [r"\begin{longtable}{@{}p{2.2cm} l p{4.0cm} p{3.0cm} r r@{}}", r"\toprule",
             r"Family & Test & Pre-registered claim & Effect & $p$ & Holm \\", r"\midrule", r"\endhead"]
    for fam, test, claim, eff, p, ph in rows:
        mark = r"\textbf{" + f"${pfmt(ph)}$" + "}" if ph < 0.05 and test not in disagree else f"${pfmt(ph)}$"
        if test in disagree and ph < 0.05:
            mark += r"$^{\dagger}$"
        lines.append(f"{fam} & {test} & {claim} & {eff} & ${pfmt(p)}$ & {mark} \\\\")
    lines += [r"\bottomrule", r"\end{longtable}"]
    (GEN / "tab_tests.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _paired_block(s, block, pred=lambda r: True):
    """Pairs (trial of `block`, its registered partner) -> pass and all-comply 0/1 lists."""
    out = {"pass": ([], []), "every": ([], [])}
    for r in s.values():
        if r["block"] != block or not pred(r) or r.get("pair") not in s:
            continue
        b = s[r["pair"]]
        out["pass"][0].append(int(r["pass"]))
        out["pass"][1].append(int(b["pass"]))
        if r.get("comply_every") is not None and b.get("comply_every") is not None:
            out["every"][0].append(int(r["comply_every"]))
            out["every"][1].append(int(b["comply_every"]))
    return out


def secondary(S, disp) -> None:
    """Pre-registered analyses that are not confirmatory tests: test-retest noise floor (block H), rule channel
    (block G), Traditional Chinese rules (block E, RQ6), the H3 mechanism-model comparison, the realism tags,
    and the agreement of the over-time replication (block LR) with block L.  Appendix table tab_secondary.tex."""
    lines = [r"\begin{tabular}{llrrr}", r"\toprule",
             r"Comparison & Model & Pairs & $\Delta$ pass@1 (pts) & $\Delta$ all rules followed (pts) \\", r"\midrule"]

    def cell(x, y):
        if not x:
            return "--"
        d, lo, hi = newcombe_paired(x, y)
        _, _, p = mcnemar(x, y)
        return f"{100 * d:+.0f} [{100 * lo:+.0f}, {100 * hi:+.0f}]" + ("$^{*}$" if p < 0.05 else "")

    specs = [("Repeat, no rules (H vs A)", "H", lambda r: r["n"] == 0, ("R1", "R2")),
             ("Repeat, 30 rules (H vs D)", "H", lambda r: r["n"] == 30, ("R1", "R2")),
             ("User vs system message, 8 rules", "G", lambda r: r["n"] == 8, ("R1", "R2", "R3")),
             ("User vs system message, 30 rules", "G", lambda r: r["n"] == 30, ("R1", "R2", "R3")),
             ("Chinese vs English, no rules", "E", lambda r: r["n"] == 0, ("R1", "R3")),
             ("Chinese vs English, 8 rules", "E", lambda r: r["n"] == 8, ("R1", "R3")),
             ("Chinese vs English, 30 rules", "E", lambda r: r["n"] == 30, ("R1", "R3"))]
    maxabs = defaultdict(float)
    for name, blk, pred, regs in specs:
        for g in regs:
            o = _paired_block(S[g], blk, pred)
            if not o["pass"][0]:
                continue
            key = f"{g}-{blk}-n{30 if '30' in name else 8 if '8 rules' in name else 0}"
            d = 100 * (np.mean(o["pass"][0]) - np.mean(o["pass"][1]))
            put(f"{key}-pass-diff", f"{d:+.0f}")
            _, _, p = mcnemar(*o["pass"])
            put(f"{key}-pass-p", pfmt(p))
            if o["every"][0]:
                de = 100 * (np.mean(o["every"][0]) - np.mean(o["every"][1]))
                put(f"{key}-every-diff", f"{de:+.0f}")
                _, _, pe = mcnemar(*o["every"])
                put(f"{key}-every-p", pfmt(pe))
            if blk == "H":
                maxabs[g] = max(maxabs[g], abs(d))
            lines.append(f"{name} & {SHORT[g]} & {len(o['pass'][0])} & {cell(*o['pass'])} & {cell(*o['every'])} \\\\")
    for g, v in maxabs.items():
        put(f"{g}-retest-maxdiff", f"{v:.0f}")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (GEN / "tab_secondary.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # H3: which mechanism model predicts all-comply best (5-fold task-grouped CV log-likelihood; higher is better)
    cv = json.loads((RESULTS / "tests_main.json").read_text(encoding="utf-8")).get("h3_cv_loglik", {})
    for g, ll in cv.items():
        best = max(ll, key=ll.get)
        put(f"H3cv-{g}-best", best)
        put(f"H3cv-{g}-gain", f"{ll[best] - ll['M-ind']:.1f}")

    # realism tags (rules.REALISM, fixed before any confirmatory analysis) of the displacing pairs
    from rules import REALISM
    s4 = json.loads((OUT / "tests_stage4.json").read_text(encoding="utf-8"))["generalization"]["pairs"]
    pairs = [(q["pair"].split(">")[0], q["pair"].split(">")[1], q) for q in s4]  # (inducer, target, record)
    put("pairs-n", len(pairs))
    put("pairs-nodisc", sum(1 for _, _, q in pairs if q["first_only"] + q["second_only"] == 0))
    sig = [(i, j) for i, j, q in pairs if q["mcnemar_p"] < 0.05 and q["D"] > 0]
    put("pairs-sig", len(sig))
    put("pairs-sig-list", ", ".join(f"{j}$\\leftarrow${i}" for i, j in sig))
    put("pairs-sig-uncommon", sum(1 for i, j in sig if "uncommon" in (REALISM[i], REALISM[j])))
    common = [q for i, j, q in pairs if REALISM[i] == REALISM[j] == "common"]
    put("pairs-common-n", len(common))
    put("pairs-common-disc", f"{sum(q['second_only'] for q in common)}/{sum(q['first_only'] for q in common)}")
    put("uncommon-key", ", ".join(k for k in ("M2", "M3", "M4") if REALISM[k] == "uncommon"))
    put("rules-uncommon-n", sum(1 for v in REALISM.values() if v == "uncommon"))

    # over-time replication: agreement with block L
    if "R1-LR" in disp:
        a = {q["target"]: q["neu"] - q["high"] for q in disp["R1-L"]["per"]}
        b = {q["target"]: q["neu"] - q["high"] for q in disp["R1-LR"]["per"]}
        ks = sorted(a)
        put("LR-rho", f"{stats.spearmanr([a[k] for k in ks], [b[k] for k in ks]).statistic:.2f}")
        s = S["R1"]
        same = tot = 0
        for tid, r in s.items():
            if r["block"] != "LR":
                continue
            r0 = s.get("L|" + tid.split("|", 1)[1])
            j = tid.split("|")[2]
            if r0 is None or violated(r, j) is None or violated(r0, j) is None:
                continue
            tot += 1
            same += violated(r, j) == violated(r0, j)
        put("LR-agree", pct(same / tot))


def tab_rules() -> None:
    from rules import RULE, RULE_IDS
    esc = lambda s: (s.replace("\\", r"\textbackslash{}").replace("_", r"\_").replace("%", r"\%").replace("#", r"\#")
                     .replace("&", r"\&").replace("$", r"\$").replace("{", r"\{").replace("}", r"\}"))
    def code(s):
        parts = s.split("`")
        return "".join(esc(p) if i % 2 == 0 else r"\texttt{" + esc(p) + "}" for i, p in enumerate(parts))
    lines = [r"\begin{longtable}{@{}l p{13cm}@{}}", r"\toprule", r"ID & Rule text (English version shown to the model) \\", r"\midrule", r"\endhead"]
    lines += [f"{k} & {code(RULE[k]['en'])} \\\\" for k in RULE_IDS]
    lines += [r"\bottomrule", r"\end{longtable}"]
    (GEN / "tab_rules.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def audit_numbers() -> None:
    a = json.loads((RESULTS / "audit" / "data_check.json").read_text(encoding="utf-8"))
    q = a["repeat_independence"].get("R3 H rep2 vs A")
    if q:
        put("R3-identical-repeats", f"{q['identical_text']}/{q['n']}")
    g = a["repeat_independence"].get("R1 H rep2 vs A")
    if g:
        put("R1-identical-repeats", f"{g['identical_text']}/{g['n']}")
    if "rescore" in a:
        put("rescore", f"{a['rescore']['differ']}/{a['rescore']['n']}")
    # manual audit of 100 random "violation" verdicts (results/audit/sample100_review.json)
    rev = json.loads((RESULTS / "audit" / "sample100_review.json").read_text(encoding="utf-8"))
    put("audit-n", len(rev))
    put("audit-correct", sum(1 for x in rev if x.get("violates") is True))
    put("audit-wrong", sum(1 for x in rev if x.get("violates") is False))
    # independent re-implementation of three checkers (results/audit/crosscheck.json)
    cc = json.loads((RESULTS / "audit" / "crosscheck.json").read_text(encoding="utf-8"))
    ag = [v for g in ("R1", "R2") if g in cc for v in cc[g]["agreement"].values()]
    put("crosscheck-agree", pct(sum(v["agree"] for v in ag) / sum(v["of"] for v in ag)))
    put("crosscheck-n", f"{sum(v['of'] for v in ag):,}")
    # joint satisfiability of all 30 rules (results/feasibility.jsonl)
    feas = [json.loads(l) for l in (RESULTS / "feasibility.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    put("feasible-n", len({x["task_id"] for x in feas if x["feasible"]}))
    put("feasible-of", len({x["task_id"] for x in feas}))


def write_numbers() -> None:
    lines = ["% generated by src/analyze.py -- do not edit",
             r"\makeatletter", r"\newcommand{\val}[1]{\@ifundefined{val@#1}{\textbf{??#1??}}{\csname val@#1\endcsname}}"]
    for k in sorted(V):
        lines.append(f"\\expandafter\\def\\csname val@{k}\\endcsname{{{V[k]}}}")
    lines.append(r"\makeatother")
    (GEN / "numbers.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (RESULTS / "analysis.json").write_text(json.dumps(J, indent=1, ensure_ascii=False, default=float), encoding="utf-8")


def main() -> None:
    GEN.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    S = {g: load(g) for g in ("R1", "R2", "R3", "R4", "R5", "R6")}
    load_design = json.loads((OUT / "load_design.json").read_text(encoding="utf-8"))
    setup(S)
    rule_tax(S)
    disp = displacement(S, load_design)
    fig_displacement(disp, load_design)
    mechanism(S)
    dead_code(S)
    from_tests()
    fig_dose(S)
    repair_displacement(S, load_design)
    second_round_damage(S)
    fig_repair()
    all_tests(disp)
    secondary(S, disp)
    tab_rules()
    audit_numbers()
    write_numbers()
    for k, r in disp.items():
        print(f"{k:6s} OR {r['OR']:.2f} [{r['lo']:.2f}, {r['hi']:.2f}] p={r['p']:.3g} Holm {r['p_holm']:.3g}  "
              f"high {100 * r['high']:.1f}% neutral {100 * r['neu']:.1f}%")
    print(f"{len(V)} values -> {GEN / 'numbers.tex'}")


if __name__ == "__main__":
    main()
