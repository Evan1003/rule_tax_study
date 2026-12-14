---
name: literature-search
description: Find and verify related work for the rule-tax study (instruction following with many constraints, agent rule files such as AGENTS.md/CLAUDE.md, negated instructions, self-correction). Use when the related-work section needs a new source, when a reviewer asks "has this been done", or before claiming novelty.
---

# Literature search with verification

## 1. Search

Run several WebSearch queries in parallel, from different angles:

- the phenomenon: `"instruction following" many constraints LLM degradation`, `constraint interference code generation LLM`;
- the artifact: `AGENTS.md empirical study`, `CLAUDE.md context files coding agents`;
- the mechanism: `negated instructions language models`, `ironic rebound "do not mention" LLM`;
- the remedy: `self-correction external feedback LLM code`, `linter feedback repair LLM`.

Prefer arXiv, ACL Anthology, NeurIPS/ICLR/ICML proceedings and MSR/ICSE papers. Blogs only for tool behaviour
(for example, where a tool inserts its rule file), and say so in the text.

## 2. Verify every candidate (no citation from memory)

1. Open the abstract page with WebFetch and read what the paper actually measures and finds.
2. Record the venue and year exactly; for arXiv-only work, write "arXiv preprint".
3. Add a bib entry with a `url` (and `doi` if available) to `paper/references.bib`.
4. Add one line to `paper/references_verification.md`: `` `key` | URL | what it finds ``.

## 3. Position the study

For each verified source, write one sentence: what it shows, and how this study differs (task type,
number of rules, interaction between rules, models). A novelty claim ("we are the first to ...") needs a
search log showing what was looked for; otherwise write "we are not aware of ...".

Finish with the `citation-check` skill.
