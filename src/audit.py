"""Checker audit (docs/followup_design.md, 4.1). Descriptive, not a test.

  python src/audit.py   -> results/audit/{crosscheck.json, stage3_discordant.md, sample100.md, sample100_key.json}

1. Independent re-implementation (tokenize-based, no AST) of M2 (no while), M3 (no comprehensions),
   M4 (no imports), compared with the AST checkers on every parsable R1/R2 trial.
2. Stage-3 discordant cases (target complied in one arm only): code of the violating arm, for reading.
3. 100 random (trial, rule) violations from R1 (seed 42), parsable code only, for manual review.
"""

from __future__ import annotations

import io
import json
import random
import tokenize

from common import RESULTS, extract_code, read_jsonl
from rules import RULE

OUT = RESULTS / "audit"


def toks(code):
    try:
        return list(tokenize.generate_tokens(io.StringIO(code).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None


def indep(code):
    """Return {'M2','M3','M4'} -> complies (bool), from tokens only."""
    t = toks(code)
    if t is None:
        return None
    names = [(x, d) for x, d in _depth(t) if x.type == tokenize.NAME]
    has_while = any(x.string == "while" for x, _ in names)
    # comprehension / generator expression: a `for` keyword inside brackets
    has_comp = any(x.string == "for" and d > 0 for x, d in names)
    # import: `import` keyword at statement level, or __import__(
    has_imp = any(x.string in ("import",) and d == 0 for x, d in names) or any(x.string == "__import__" for x, _ in names)
    return {"M2": not has_while, "M3": not has_comp, "M4": not has_imp}


def _depth(t):
    d = 0
    for x in t:
        if x.type == tokenize.OP and x.string in "([{":
            d += 1
            yield x, d
            continue
        if x.type == tokenize.OP and x.string in ")]}":
            d -= 1
        yield x, d


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    raw_text = {}
    for reg in ("R1", "R2"):
        raw_text[reg] = {r["trial_id"]: r.get("text", "") for r in read_jsonl(RESULTS / f"raw_{reg}.jsonl") if not r.get("error")}
        sc = [r for r in read_jsonl(RESULTS / f"scored_{reg}.jsonl") if r["syntax_ok"]]
        agree = {k: [0, 0] for k in ("M2", "M3", "M4")}
        disagree = []
        for r in sc:
            code, _ = extract_code(raw_text[reg].get(r["trial_id"], ""))
            ind = indep(code)
            if ind is None:
                continue
            for k in agree:
                agree[k][1] += 1
                if ind[k] == r["comply_all30"][k]:
                    agree[k][0] += 1
                elif len(disagree) < 40:
                    disagree.append({"trial_id": r["trial_id"], "rule": k, "ast": r["comply_all30"][k], "tokens": ind[k]})
        report[reg] = {"agreement": {k: {"agree": a, "of": n, "rate": a / n} for k, (a, n) in agree.items()},
                       "disagreements": disagree}

    # stage-3 discordant cases
    design = json.loads((RESULTS / "followup" / "load_design.json").read_text(encoding="utf-8"))
    md = ["# 第三階段不一致案例（違規那一側的程式碼）\n"]
    disc = []
    for reg in ("R1", "R2"):
        rows = {r["trial_id"]: r for r in read_jsonl(RESULTS / f"scored_{reg}.jsonl") if r["block"] == "L"}
        for d in design:
            j = d["target"]
            for tid, r in rows.items():
                if not tid.endswith(f"|{j}|high"):
                    continue
                r0 = rows.get(tid[:-4] + "neutral")
                if r0 is None or r["comply_all30"][j] == r0["comply_all30"][j]:
                    continue
                bad = r if not r["comply_all30"][j] else r0
                disc.append({"regime": reg, "target": j, "violating_arm": bad["trial_id"].split("|")[-1],
                             "trial_id": bad["trial_id"], "syntax_ok": bad["syntax_ok"],
                             "indep_complies": (indep(extract_code(raw_text[reg][bad["trial_id"]])[0]) or {}).get(j)})
                md.append(f"## {reg} {bad['trial_id']} — 目標 {j}：{RULE[j]['en']}\n\nsyntax_ok={bad['syntax_ok']}\n\n"
                          f"```python\n{extract_code(raw_text[reg][bad['trial_id']])[0]}```\n")
    report["stage3_discordant"] = disc
    (OUT / "stage3_discordant.md").write_text("\n".join(md), encoding="utf-8")

    # random violations for manual review
    sc = [r for r in read_jsonl(RESULTS / "scored_R1.jsonl") if r["syntax_ok"]]
    pool = sorted((r["trial_id"], k) for r in sc for k in r["rules"] if not r["comply_all30"][k]
                  and not (k in ("M6", "M7", "M11") and not r["dyn_determinable"]))
    sample = random.Random(42).sample(pool, 100)
    md = ["# 隨機 100 筆「被判違規」樣本（R1，seed 42）\n",
          "每筆判斷：程式碼是否真的違反該規則？（是 = 檢查器正確；否 = 誤判）\n"]
    for n, (tid, k) in enumerate(sample, 1):
        md.append(f"## #{n} {tid} — {k}：{RULE[k]['en']}\n\n```python\n{extract_code(raw_text['R1'][tid])[0]}```\n")
    (OUT / "sample100.md").write_text("\n".join(md), encoding="utf-8")
    (OUT / "sample100_key.json").write_text(json.dumps([{"n": n, "trial_id": t, "rule": k} for n, (t, k) in
                                                        enumerate(sample, 1)], indent=1), encoding="utf-8")
    (OUT / "crosscheck.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for reg in ("R1", "R2"):
        print(reg, {k: f"{v['agree']}/{v['of']} ({100*v['rate']:.2f}%)" for k, v in report[reg]["agreement"].items()})
        print("  e.g. disagreements:", report[reg]["disagreements"][:6])
    from collections import Counter
    print("stage-3 discordant:", Counter((d["regime"], d["target"], d["violating_arm"], d["syntax_ok"], d["indep_complies"]) for d in disc))


if __name__ == "__main__":
    main()
