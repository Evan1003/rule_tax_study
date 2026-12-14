---
name: regenerate-paper
description: Regenerate every number, table and figure of the rule-tax papers from the scored data and rebuild the English and Chinese PDFs. Use after new data are scored and audited, after changing src/analyze.py, or when a figure or \val number needs updating.
---

# Regenerate numbers, figures and both papers

All numbers in `paper/main.tex` and `paper/main_zh.tex` are `\val{key}` macros defined in
`paper/generated/numbers.tex`. **Never type a result into the LaTeX source**; add a `put("key", value)` line to
`src/analyze.py` instead, then use `\val{key}` in **both** papers.

## Steps (repository root)

1. Make sure the data passed the `results-audit` skill.
2. Re-run the pre-registered tests whose inputs changed (each writes a JSON file that `analyze.py` reads):
   ```bash
   python src/test_main.py         # H1-H6
   python src/test_followup.py     # stage 2
   python src/test_load.py         # stage 3 (add --regimes R3,R5 for stage 4.2; it overwrites tests_load.json)
   python src/test_stage4.py
   python src/test_stage5.py
   python src/test_stage7.py
   ```
3. Numbers, tables, figures:
   ```bash
   python src/analyze.py           # -> paper/generated/*.tex, paper/figures/*.pdf, results/analysis.json
   ```
   Compare the printed value count with the previous run; a drop means a key disappeared.
4. Build (latexmk is unreliable on this MiKTeX install, so call the engines directly):
   ```bash
   cd paper
   pdflatex -interaction=nonstopmode main && bibtex main && pdflatex -interaction=nonstopmode main && pdflatex -interaction=nonstopmode main
   xelatex -interaction=nonstopmode main_zh && bibtex main_zh && xelatex -interaction=nonstopmode main_zh && xelatex -interaction=nonstopmode main_zh
   ```
5. Run the `citation-check` skill (`python src/paper_check.py`). It must report 0 errors: no undefined `\val`
   (would print **??key??**), no undefined references, main text (up to the Conclusion) at most 10 pages.
6. Look at every changed figure. If a number changed direction or lost significance, update the sentence that
   interprets it in both papers — the macro updates the number, not the claim.

## Pitfalls seen in this project

- Editing LaTeX with Python string literals: `"\val"` becomes a vertical-tab character and `"\t"` a tab.
  Use raw strings or the Edit tool, then scan the files for control characters.
- A Bayesian mixed model that does not converge (posterior SD ~ 0) gives a different beta on every run;
  `analyze.py` then reports the robust GLM instead. A main hypothesis counts as supported only if both agree.
