"""Static checks of the papers before submission (no API calls, no LaTeX run needed).

    python src/paper_check.py            # all checks, exit code 1 if any ERROR
    python src/paper_check.py --only cite,val

Checks
  cite    every \\cite key exists in references.bib; bib entries never cited; entries without url/doi
  val     every \\val{key} used in main.tex / main_zh.tex is defined in generated/numbers.tex
  parity  the English and Chinese papers use the same \\val keys and the same citations
  digits  numbers typed by hand in the prose (outside \\val, tables, math labels) -- warnings only
  prereg  the latest sha256 recorded in docs/prereg_timestamp.txt for each file vs the file now
  pdf     ??key?? markers or undefined references left in the LaTeX logs; page counts
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAPER = ROOT / "paper"
TEX = {"en": PAPER / "main.tex", "zh": PAPER / "main_zh.tex"}

errors, warnings = [], []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def strip_comments(s):
    return re.sub(r"(?<!\\)%.*", "", s)


def tex(lang):
    return strip_comments(TEX[lang].read_text(encoding="utf-8"))


def cite_keys(s):
    keys = set()
    for m in re.finditer(r"\\cite[tp]?\*?(?:\[[^\]]*\])*\{([^}]*)\}", s):
        keys.update(k.strip() for k in m.group(1).split(",") if k.strip())
    return keys


def val_keys(s):
    return set(re.findall(r"\\val\{([^}]*)\}", s))


def bib_entries():
    text = (PAPER / "references.bib").read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)\n\}", text, re.S):
        out[m.group(2)] = (m.group(1).lower(), m.group(3))
    return out


def check_cite():
    bib = bib_entries()
    used = set()
    for lang in TEX:
        keys = cite_keys(tex(lang))
        used |= keys
        for k in sorted(keys - bib.keys()):
            err(f"[cite] {TEX[lang].name}: \\cite{{{k}}} not in references.bib")
    for k in sorted(bib.keys() - used):
        warn(f"[cite] bib entry '{k}' is never cited")
    for k, (_, body) in sorted(bib.items()):
        if k in used and not re.search(r"\b(url|doi|eprint)\s*=", body, re.I):
            warn(f"[cite] '{k}' has no url/doi/eprint -- harder to verify")
    print(f"cite   : {len(used)} keys cited, {len(bib)} bib entries")


def defined_vals():
    s = (PAPER / "generated" / "numbers.tex").read_text(encoding="utf-8")
    return set(re.findall(r"\\csname val@(.*?)\\endcsname", s))


def check_val():
    have = defined_vals()
    for lang in TEX:
        used = val_keys(tex(lang))
        for k in sorted(used - have):
            err(f"[val] {TEX[lang].name}: \\val{{{k}}} undefined (prints ??{k}??)")
        print(f"val    : {TEX[lang].name} uses {len(used)} keys, {len(used - have)} undefined")
    gen = "".join(p.read_text(encoding="utf-8") for p in (PAPER / "generated").glob("tab_*.tex"))
    if "??" in gen:
        err("[val] a generated table contains '??'")


def check_parity():
    en, zh = tex("en"), tex("zh")
    for name, f in (("val", val_keys), ("cite", cite_keys)):
        a, b = f(en), f(zh)
        for k in sorted(a - b):
            warn(f"[parity] {name} '{k}' in English paper only")
        for k in sorted(b - a):
            warn(f"[parity] {name} '{k}' in Chinese paper only")
    print("parity : compared \\val keys and citations of both papers")


def check_digits():
    """Flag numbers like 37% or 0.42 typed directly into prose (they should come from \\val)."""
    n = 0
    for lang in TEX:
        body = tex(lang)
        body = body[body.find("\\begin{document}"):]
        for i, line in enumerate(body.splitlines(), 1):
            if re.match(r"\s*\\(input|label|ref|cref|includegraphics|caption\{Seeds)", line):
                continue
            prose = re.sub(r"\\val\{[^}]*\}|\\(cite[tp]?|ref|cref|Cref|label|url|code|texttt|rul)\{[^}]*\}", "", line)
            prose = re.sub(r"\[[^\]]*\]", "", prose)
            for m in re.finditer(r"(?<![\w.{-])(\d+\.\d+|\d{2,}(?:,\d{3})*)\s*(\\%|%)?", prose):
                tok = m.group(0).strip()
                if re.fullmatch(r"(19|20)\d\d", tok) or tok in {"30", "15", "100", "200"}:
                    continue  # years and design constants (30 rules, 15-rule file, 100 tasks)
                n += 1
                if n <= 200:
                    warn(f"[digits] {TEX[lang].name}:{i}: hand-typed number '{tok}' -- is it a design constant?")
    print(f"digits : {n} hand-typed numbers flagged (review; design constants are fine)")


def check_prereg():
    lines = (ROOT / "docs" / "prereg_timestamp.txt").read_text(encoding="utf-8").splitlines()
    latest = {}
    for ln in lines:
        m = re.match(r"([0-9a-f]{64}) \*(.+)", ln.strip())
        if m:
            latest[m.group(2)] = m.group(1)
    for f, h in latest.items():
        p = ROOT / f
        if not p.exists():
            err(f"[prereg] {f} recorded but missing")
            continue
        now = hashlib.sha256(p.read_bytes()).hexdigest()
        if now != h:
            warn(f"[prereg] {f} changed after its last registered hash "
                 "(fine only if the change is a logged amendment, not a change to a pre-registered test)")
    print(f"prereg : {len(latest)} registered files checked against their latest hash")


def check_pdf():
    for stem in ("main", "main_zh"):
        log = PAPER / f"{stem}.log"
        if not log.exists():
            warn(f"[pdf] {log.name} missing -- build the paper first")
            continue
        s = log.read_text(encoding="utf-8", errors="replace")
        pages = re.search(r"Output written on .*?\((\d+) pages", s)
        print(f"pdf    : {stem}.pdf {pages.group(1) if pages else '?'} pages")
        if re.search(r"undefined references|Citation .* undefined|Reference .* undefined", s):
            err(f"[pdf] {log.name}: undefined references/citations")
        if "Rerun to get" in s:
            warn(f"[pdf] {log.name}: LaTeX asks for another run")
        over = re.findall(r"Overfull \\hbox \((\d+\.\d+)pt", s)
        big = [float(x) for x in over if float(x) > 5]
        if big:
            warn(f"[pdf] {log.name}: {len(big)} overfull boxes > 5pt (max {max(big):.0f}pt)")
        aux = (PAPER / f"{stem}.aux")
        if aux.exists():
            m = re.search(r"\\newlabel\{sec:conclusion\}\{\{[^}]*\}\{(\d+)\}", aux.read_text(encoding="utf-8", errors="replace"))
            if m:
                print(f"         conclusion starts on page {m.group(1)} (main text limit: 10)")
                if int(m.group(1)) > 10:
                    err(f"[pdf] {stem}: main text longer than 10 pages")


CHECKS = {"cite": check_cite, "val": check_val, "parity": check_parity,
          "digits": check_digits, "prereg": check_prereg, "pdf": check_pdf}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(CHECKS))
    a = ap.parse_args()
    for name in a.only.split(","):
        CHECKS[name.strip()]()
    print()
    for w in warnings:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print(f"\n{len(errors)} error(s), {len(warnings)} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
