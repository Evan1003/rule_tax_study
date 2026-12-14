---
name: citation-check
description: Check the rule-tax papers before submission - citations exist and are verified, every \val number is defined, English and Chinese papers match, no hand-typed results, pre-registration hashes, page limits. Use before every submission or after editing either paper.
---

# Citation and claim check

## 1. Automatic checks

```bash
python src/paper_check.py                  # all checks; exit code 1 on any ERROR
python src/paper_check.py --only cite,val  # a subset
```

| Check | ERROR when | WARN when |
|---|---|---|
| `cite` | a `\cite` key is missing from `references.bib` | a bib entry is never cited, or has no url/doi |
| `val` | a `\val{key}` is undefined | — |
| `parity` | — | English and Chinese papers use different `\val` keys or citations |
| `digits` | — | a number is typed into the prose; it must be a design constant (30 rules, 100 tasks, seed 42 ...) — anything measured must become a `\val` |
| `prereg` | a registered file is missing | a file changed after its last registered sha256 (needs a change-log entry) |
| `pdf` | undefined references, or the Conclusion starts after page 10 | LaTeX wants another run; overfull boxes > 5pt |

## 2. Manual verification of each citation

`paper/references_verification.md` records, for every bib key, the URL used and what the work actually finds.
For each **new** or **changed** citation:

1. Open the URL (arXiv abs page, ACL Anthology, proceedings page) with WebFetch; do not trust memory.
2. Check title, authors, year and venue against the bib entry; fix the entry, not the log.
3. Write one line in the log: `` `key` | URL | what it finds ``.
4. Read every sentence in both papers that cites the key. If the sentence claims something the log does not
   support, change the sentence (this removed an unsupported "stable correctness" claim about StyleMBPP).

## 3. Claim check

For each claim in the abstract, the conclusion and each results paragraph, find the test in Appendix A
(`paper/generated/tab_tests.tex`) or the `\val` key behind it. A claim of an effect needs a supported test
(Holm p < 0.05; for H1-H6 also the robust GLM). Not-significant results must be worded as "no reliable
difference", never as "no effect".

Report: errors, warnings worth fixing, and every sentence you changed.
