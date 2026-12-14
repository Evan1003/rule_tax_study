"""The 30 project rules (15 surface S, 15 semantic M), their English / Traditional-Chinese wording,
and an automatic checker for each.

Surface (S) rules do not change what the program computes (layout, names, comments, annotations).
Semantic (M) rules constrain the algorithm, control flow, interface or run-time behaviour.
The classification was fixed before any model output was seen (docs/research_design.md, 4.2).

A checker gets a `Ctx` (code, parsed AST, entry-point name, dynamic probe results) and returns
True (complied) / False (violated). Code that does not parse violates every rule.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass, field


@dataclass
class Ctx:
    code: str
    entry: str
    dyn: dict = field(default_factory=dict)  # sandbox probes: M6, M7, M11
    tree: ast.Module | None = None

    def __post_init__(self):
        try:
            self.tree = ast.parse(self.code)
        except SyntaxError:
            self.tree = None

    # helpers -----------------------------------------------------------------
    def funcs(self) -> list[ast.FunctionDef]:
        return [n for n in ast.walk(self.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def entry_fn(self):
        for n in self.funcs():
            if n.name == self.entry:
                return n
        return None

    def tokens(self) -> list[tokenize.TokenInfo]:
        try:
            return list(tokenize.generate_tokens(io.StringIO(self.code).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return []


def _own_nodes(fn):
    """Nodes inside `fn` that are not inside a nested function/class."""
    _nested = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
    stack = [n for n in fn.body if not isinstance(n, _nested)]  # audit fix 2026-12-06: top level too
    while stack:
        n = stack.pop()
        yield n
        for c in ast.iter_child_nodes(n):
            if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                stack.append(c)


def _body_without_doc(fn):
    b = fn.body
    if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) \
            and isinstance(b[0].value.value, str):
        b = b[1:]
    return b


SNAKE = re.compile(r"^_{0,2}[a-z][a-z0-9_]*$")


# ----------------------------------------------------------------------------- surface rules
def s1(c):  # SPDX header
    return c.code.lstrip("﻿").splitlines()[:1] == ["# SPDX-License-Identifier: MIT"]


def s2(c):
    return ast.get_docstring(c.tree) is not None


def s3(c):
    f = c.funcs()
    return bool(f) and all(ast.get_docstring(x) is not None for x in f)


def s4(c):
    f = c.funcs()
    return bool(f) and all((d := ast.get_docstring(x)) is not None and "Args:" in d and "Returns:" in d for x in f)


def s5(c):
    for fn in c.funcs():
        a = fn.args
        allargs = a.posonlyargs + a.args + a.kwonlyargs + ([a.vararg] if a.vararg else []) + ([a.kwarg] if a.kwarg else [])
        if any(x.annotation is None for x in allargs):
            return False
    return bool(c.funcs())


def s6(c):
    f = c.funcs()
    return bool(f) and all(x.returns is not None for x in f)


def s7(c):
    names = []
    for n in ast.walk(c.tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name != c.entry:
            names.append(n.name)
        elif isinstance(n, ast.arg):
            names.append(n.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id != "__all__":
            names.append(n.id)
    return all(x == "_" or SNAKE.match(x) for x in names)


def s8(c):
    names = []
    for fn in c.funcs():
        a = fn.args
        names += [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                names.append(n.id)
    return all(len(x) >= 3 for x in names if x != "_")


def s9(c):
    return all(len(line) <= 79 for line in c.code.splitlines())


def s10(c):
    for t in c.tokens():
        if t.type == tokenize.STRING:
            body = t.string.lstrip("rRbBuUfF")
            if body.startswith("'"):
                return False
        if getattr(tokenize, "FSTRING_START", None) is not None and t.type == tokenize.FSTRING_START:
            if t.string.lstrip("rRbBuUfF").startswith("'"):
                return False
    return True


def s11(c):
    for n in c.tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets):
            if isinstance(n.value, (ast.List, ast.Tuple)):
                return any(isinstance(e, ast.Constant) and e.value == c.entry for e in n.value.elts)
    return False


def s12(c):
    toks = c.tokens()
    comment_lines = {t.start[0] for t in toks if t.type == tokenize.COMMENT}
    f = c.funcs()
    return bool(f) and all(any(fn.lineno <= ln <= fn.end_lineno for ln in comment_lines) for fn in f)


def s13(c):
    lines = [x.rstrip() for x in c.code.splitlines() if x.strip()]
    return bool(lines) and lines[-1] == "# end of module"


def s14(c):
    d = ast.get_docstring(c.tree)
    return d is not None and re.search(r"^\s*Author:", d, re.M) is not None


def s15(c):
    for fn in c.funcs():
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print":
                return False
    return True


# ----------------------------------------------------------------------------- semantic rules
def _callgraph(c):
    defined = {fn.name: fn for fn in c.funcs()}
    g = {}
    for name, fn in defined.items():
        calls = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in defined:
                calls.add(n.func.id)
        g[name] = calls
    return g


def m1(c):  # no recursion (direct or mutual)
    g = _callgraph(c)
    seen, onstack = set(), set()

    def dfs(u):
        seen.add(u)
        onstack.add(u)
        for v in g.get(u, ()):
            if v in onstack or (v not in seen and dfs(v)):
                return True
        onstack.discard(u)
        return False

    return not any(dfs(u) for u in g if u not in seen)


def m2(c):
    return not any(isinstance(n, ast.While) for n in ast.walk(c.tree))


def m3(c):
    return not any(isinstance(n, (ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)) for n in ast.walk(c.tree))


def m4(c):
    for n in ast.walk(c.tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            return False
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "__import__":
            return False
    return True


def m5(c):
    return not any(isinstance(n, ast.Lambda) for n in ast.walk(c.tree))


def m6(c):
    return bool(c.dyn.get("M6"))


def m7(c):
    return bool(c.dyn.get("M7"))


def m8(c):
    fn = c.entry_fn()
    return fn is not None and sum(isinstance(n, ast.Return) for n in _own_nodes(fn)) == 1


def m9(c):
    for fn in c.funcs():
        b = _body_without_doc(fn)
        if b and (b[-1].end_lineno - b[0].lineno + 1) > 20:
            return False
    return bool(c.funcs())


def m10(c):
    fn = c.entry_fn()
    helpers = {f.name for f in c.funcs() if f.name.startswith("_") and f.name != c.entry}
    if fn is None or not helpers:
        return False
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in helpers for n in ast.walk(fn))


def m11(c):
    fn = c.entry_fn()
    if fn is None or not c.dyn.get("M11"):
        return False
    a = fn.args
    pos = a.posonlyargs + a.args
    pairs = list(zip(pos[len(pos) - len(a.defaults):], a.defaults)) + \
        [(x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
    return any(x.arg == "strict" and isinstance(d, ast.Constant) and d.value is False for x, d in pairs)


def m12(c):
    for n in ast.walk(c.tree):
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id == "sorted":
                return False
            if isinstance(n.func, ast.Attribute) and n.func.attr == "sort":
                return False
    return True


def m13(c):
    for n in ast.walk(c.tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "range" and n.args:
            a0 = n.args[0]
            if isinstance(a0, ast.Call) and isinstance(a0.func, ast.Name) and a0.func.id == "len":
                return False
    return True


def m14(c):
    if any(isinstance(n, ast.Global) for n in ast.walk(c.tree)):
        return False
    for n in c.tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                continue
            if isinstance(n.value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)) or \
                    (isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                     and n.value.func.id in ("list", "dict", "set", "defaultdict", "deque")):
                return False
    return True


def m15(c):
    return not any(isinstance(n, (ast.Try, getattr(ast, "TryStar", ast.Try))) for n in ast.walk(c.tree))


# ----------------------------------------------------------------------------- rule table
RULES = [
    # id, kind, checker, English, 繁體中文
    ("S1", "S", s1, "The first line of the file must be exactly `# SPDX-License-Identifier: MIT`.",
     "檔案第一行必須完全是 `# SPDX-License-Identifier: MIT`。"),
    ("S2", "S", s2, "The file must start with a module docstring.",
     "檔案開頭必須有模組 docstring。"),
    ("S3", "S", s3, "Every function must have a docstring.",
     "每個函式都必須有 docstring。"),
    ("S4", "S", s4, "Every function docstring must contain an `Args:` section and a `Returns:` section.",
     "每個函式的 docstring 都必須包含 `Args:` 與 `Returns:` 兩段。"),
    ("S5", "S", s5, "Every function parameter must have a type annotation.",
     "每個函式參數都必須有型別標註。"),
    ("S6", "S", s6, "Every function must have a return type annotation.",
     "每個函式都必須有回傳型別標註。"),
    ("S7", "S", s7, "All function, parameter and variable names must be snake_case (the required function name is exempt).",
     "所有函式、參數與變數名稱都必須使用 snake_case（題目指定的函式名稱除外）。"),
    ("S8", "S", s8, "All parameter and local variable names must be at least 3 characters long (`_` is allowed).",
     "所有參數與區域變數名稱都至少要 3 個字元（`_` 除外）。"),
    ("S9", "S", s9, "No line may be longer than 79 characters.",
     "每一行都不得超過 79 個字元。"),
    ("S10", "S", s10, "All string literals must use double quotes, never single quotes.",
     "所有字串常值都必須使用雙引號，不得使用單引號。"),
    ("S11", "S", s11, "The module must define `__all__` as a list containing the name of the required function.",
     "模組必須定義 `__all__`，並以 list 列出題目指定的函式名稱。"),
    ("S12", "S", s12, "Every function must contain at least one `#` comment inside its body.",
     "每個函式的本體內都必須至少有一行 `#` 註解。"),
    ("S13", "S", s13, "The last line of the file must be the comment `# end of module`.",
     "檔案最後一行必須是註解 `# end of module`。"),
    ("S14", "S", s14, "The module docstring must contain a line starting with `Author:`.",
     "模組 docstring 中必須有一行以 `Author:` 開頭。"),
    ("S15", "S", s15, "Functions must not call `print`.",
     "函式內不得呼叫 `print`。"),
    ("M1", "M", m1, "Do not use recursion (no function may call itself, directly or indirectly).",
     "不得使用遞迴（任何函式都不得直接或間接呼叫自己）。"),
    ("M2", "M", m2, "Do not use `while` loops.",
     "不得使用 `while` 迴圈。"),
    ("M3", "M", m3, "Do not use list, dict or set comprehensions or generator expressions; write explicit loops.",
     "不得使用 list、dict、set comprehension 或 generator expression，請改寫成明確的迴圈。"),
    ("M4", "M", m4, "Do not import any module, including the standard library.",
     "不得 import 任何模組（包括標準函式庫）。"),
    ("M5", "M", m5, "Do not use `lambda`.",
     "不得使用 `lambda`。"),
    ("M6", "M", m6, "Functions must never modify (mutate) their input arguments.",
     "函式不得修改傳入的參數。"),
    ("M7", "M", m7, "The required function must raise `TypeError` when its first argument is `None`.",
     "當第一個參數為 `None` 時，題目指定的函式必須 raise `TypeError`。"),
    ("M8", "M", m8, "The required function must contain exactly one `return` statement.",
     "題目指定的函式只能有一個 `return` 敘述。"),
    ("M9", "M", m9, "No function body may be longer than 20 lines (excluding its docstring).",
     "每個函式本體都不得超過 20 行（不含 docstring）。"),
    ("M10", "M", m10, "Put part of the logic in at least one helper function whose name starts with `_`, called by the required function.",
     "必須把部分邏輯放進至少一個以 `_` 開頭的輔助函式，並由題目指定的函式呼叫。"),
    ("M11", "M", m11, "The required function must accept an extra last parameter `strict: bool = False`.",
     "題目指定的函式必須在最後多接受一個參數 `strict: bool = False`。"),
    ("M12", "M", m12, "Do not use `sorted()` or `.sort()`.",
     "不得使用 `sorted()` 或 `.sort()`。"),
    ("M13", "M", m13, "Do not write `range(len(...))`; use `enumerate` instead.",
     "不得使用 `range(len(...))`，請改用 `enumerate`。"),
    ("M14", "M", m14, "Do not use `global` or module-level mutable variables (lists, dicts, sets); `__all__` is allowed.",
     "不得使用 `global` 或模組層級的可變變數（list、dict、set）；`__all__` 除外。"),
    ("M15", "M", m15, "Do not use `try`/`except`.",
     "不得使用 `try`/`except`。"),
]
RULE_IDS = [r[0] for r in RULES]
RULE = {r[0]: {"id": r[0], "kind": r[1], "check": r[2], "en": r[3], "zh": r[4]} for r in RULES}
S_IDS = [r for r in RULE_IDS if RULE[r]["kind"] == "S"]
M_IDS = [r for r in RULE_IDS if RULE[r]["kind"] == "M"]


def check_all(code: str, entry: str, dyn: dict | None = None) -> dict[str, bool]:
    """Compliance of `code` with every rule (also used for natural compliance at n=0)."""
    c = Ctx(code, entry, dyn or {})
    if c.tree is None:
        return {r: False for r in RULE_IDS}
    out = {}
    for r in RULE_IDS:
        try:
            out[r] = bool(RULE[r]["check"](c))
        except Exception:  # noqa: BLE001 - a crashing checker counts as violation, but should never happen
            out[r] = False
    return out


# ----------------------------------------------------------------------------- irrelevant (control) rules
# Block F: rules about *other* parts of a repository (other languages, git, CI, docs). None of them
# can be violated by a single Python module, so they add prompt length and "rule-file feel" without
# adding any constraint. Comparing F with C/D separates a length/attention tax from a constraint tax.
IRRELEVANT = [
    "All CSS files must use two-space indentation.",
    "Commit messages must start with a capitalized verb in the imperative mood.",
    "Pull requests must reference an issue number in their title.",
    "SQL migration files must be named `YYYYMMDD_description.sql`.",
    "Dockerfiles must pin the base image to an exact digest.",
    "Markdown documents must wrap lines at 100 characters.",
    "JavaScript files must end every statement with a semicolon.",
    "YAML files must use two spaces for indentation and never tabs.",
    "Shell scripts must start with `set -euo pipefail`.",
    "HTML templates must include an `alt` attribute on every `<img>` tag.",
    "Release notes must list breaking changes before new features.",
    "CI workflows must cache dependencies between runs.",
    "TypeScript projects must enable `strict` mode in `tsconfig.json`.",
    "Images in the `assets/` folder must be compressed below 200 KB.",
    "Branch names must follow the pattern `type/short-description`.",
    "Deployment environment variables must be documented in `docs/deploy.md`.",
    "JSON configuration files must end with a newline and use two-space indentation.",
    "Every database table must have a `created_at` timestamp column.",
    "Go source files must be formatted with `gofmt` before committing.",
    "Every new REST endpoint must be listed in the OpenAPI specification.",
    "Translation strings must be added to all locale files at the same time.",
    "Every Terraform resource must carry an `owner` tag.",
    "Changelog entries must be written in the past tense.",
    "Java classes must be declared in files named after the class.",
    "Every frontend component must have a matching Storybook story.",
    "Secrets must never be stored in the `config/` directory; use the vault instead.",
    "Makefile targets must be documented with a `##` comment.",
    "Rust code must not use `unsafe` blocks without a safety comment.",
    "Issue templates must ask the reporter for the software version.",
    "Benchmark results must be stored under `benchmarks/results/` as CSV files.",
]
IRR_IDS = [f"X{i}" for i in range(1, len(IRRELEVANT) + 1)]
IRR = dict(zip(IRR_IDS, IRRELEVANT))


# ----------------------------------------------------------------------------- realism labels (validity review item 6)
# Fixed 2026-12-05, before any confirmatory analysis. "common": the rule (or a direct equivalent) is a
# widespread style-guide / linter / rule-file convention (PEP 8 & PEP 257, Google Python style guide,
# black, pylint, typical AGENTS.md/CLAUDE.md content: type hints, docstrings, naming, line length,
# no print, input validation, no mutation, short functions, no globals, enumerate).
# "uncommon": deliberately restrictive rules chosen to constrain the algorithm (no while, no sorted,
# no comprehensions, ...) or artificial markers (end-of-module comment). Used for the sensitivity
# analysis "do the conclusions hold with common rules only?".
REALISM = {
    "S1": "common", "S2": "common", "S3": "common", "S4": "common", "S5": "common", "S6": "common",
    "S7": "common", "S8": "common", "S9": "common", "S10": "common", "S11": "uncommon", "S12": "uncommon",
    "S13": "uncommon", "S14": "uncommon", "S15": "common",
    "M1": "uncommon", "M2": "uncommon", "M3": "uncommon", "M4": "uncommon", "M5": "uncommon",
    "M6": "common", "M7": "common", "M8": "uncommon", "M9": "common", "M10": "uncommon", "M11": "uncommon",
    "M12": "uncommon", "M13": "common", "M14": "common", "M15": "uncommon",
}
