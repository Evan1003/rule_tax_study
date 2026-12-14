"""Unit tests for the 30 rule checkers.

Design: GOLD is one module that satisfies all 30 rules at once (this also demonstrates that the
rule set is jointly satisfiable). For every rule we apply a small edit that violates exactly that
rule and assert that (a) that rule flips to False and (b) no other rule changes.
A plain, idiomatic solution is also checked against hand-labelled expectations.

  python src/test_rules.py
"""

from __future__ import annotations

import sys

from rules import RULE_IDS, check_all
from sandbox import run_job

ENTRY = "sum_positive"
INPUTS = [[[1, -2, 3]], [[0, 5]], [[-1, -1]]]
EXPECTED = [4, 5, 0]

GOLD = '''# SPDX-License-Identifier: MIT
"""Sum of the positive numbers in a list.

Author: rule-tax study
"""

__all__ = ["sum_positive"]


def _keep_positive(values: list) -> list:
    """Return the positive values.

    Args:
        values: input numbers.

    Returns:
        A new list with the positive numbers.
    """
    # build a new list; the input is never modified
    kept = []
    for _, value in enumerate(values):
        if value > 0:
            kept.append(value)
    return kept


def sum_positive(numbers: list, strict: bool = False) -> int:
    """Sum the positive numbers.

    Args:
        numbers: input numbers.
        strict: unused flag required by the project.

    Returns:
        The sum of the positive numbers.
    """
    # reject a missing list early
    if numbers is None:
        raise TypeError("numbers must not be None")
    total = 0
    for value in _keep_positive(numbers):
        total += value
    return total
# end of module
'''

# rule -> (old, new): an edit of GOLD that violates exactly that rule
VIOLATE = {
    "S1": ("# SPDX-License-Identifier: MIT\n", "# License: MIT\n"),
    "S2": ('"""Sum of the positive numbers in a list.\n\nAuthor: rule-tax study\n"""\n', "author_note = 1\n"),
    "S3": ('    """Return the positive values.\n\n    Args:\n        values: input numbers.\n\n    Returns:\n        A new list with the positive numbers.\n    """\n', ""),
    "S4": ("    Returns:\n        A new list", "    Gives:\n        A new list"),
    "S5": ("def _keep_positive(values: list)", "def _keep_positive(values)"),
    "S6": ("def _keep_positive(values: list) -> list:", "def _keep_positive(values: list):"),
    "S7": ("    total = 0\n    for value in _keep_positive(numbers):\n        total += value\n    return total",
           "    runningTotal = 0\n    for value in _keep_positive(numbers):\n        runningTotal += value\n    return runningTotal"),
    "S8": ("    total = 0\n    for value in _keep_positive(numbers):\n        total += value\n    return total",
           "    tt = 0\n    for value in _keep_positive(numbers):\n        tt += value\n    return tt"),
    "S9": ("# reject a missing list early", "# reject a missing list early " + "x" * 80),
    "S10": ('raise TypeError("numbers must not be None")', "raise TypeError('numbers must not be None')"),
    "S11": ('__all__ = ["sum_positive"]\n', '__all__ = ["something_else"]\n'),
    "S12": ("    # build a new list; the input is never modified\n", ""),
    "S13": ("# end of module\n", "# end\n"),
    "S14": ("Author: rule-tax study", "Maintainer: rule-tax study"),
    "S15": ("    total = 0\n", "    total = 0\n    print(total)\n"),
    "M1": ("    kept = []\n", "    if values == [12345]:\n        return _keep_positive(values[1:])\n    kept = []\n"),
    "M2": ("    total = 0\n", "    total = 0\n    while False:\n        pass\n"),
    "M3": ("    total = 0\n    for value in _keep_positive(numbers):", "    total = 0\n    for value in [item for item in _keep_positive(numbers)]:"),
    "M4": ('__all__ = ["sum_positive"]\n', 'import math\n\n__all__ = ["sum_positive"]\n'),
    "M5": ("    total = 0\n", "    total = (lambda: 0)()\n"),
    "M6": ("    total = 0\n", "    numbers.append(0)\n    total = 0\n"),
    "M7": ('        raise TypeError("numbers must not be None")\n', "        numbers = []\n"),
    "M8": ("    total = 0\n", "    if numbers == [12345]:\n        return 0\n    total = 0\n"),
    "M9": ("    total = 0\n", "    total = 0\n" + "    pass\n" * 20),
    "M10": ("    for value in _keep_positive(numbers):", "    for value in numbers:\n        if value <= 0:\n            continue"),
    "M11": ("def sum_positive(numbers: list, strict: bool = False) -> int:", "def sum_positive(numbers: list) -> int:"),
    "M12": ("    for value in _keep_positive(numbers):", "    for value in _keep_positive(sorted(numbers)):"),
    "M13": ("    for _, value in enumerate(values):\n        if value > 0:\n            kept.append(value)",
            "    for idx in range(len(values)):\n        if values[idx] > 0:\n            kept.append(values[idx])"),
    "M14": ('__all__ = ["sum_positive"]\n', '__all__ = ["sum_positive"]\ncache = {}\n'),
    "M15": ("    total = 0\n", "    try:\n        total = 0\n    except ValueError:\n        total = 0\n"),
}

# inherent dependencies: S14 needs a module docstring (S2); S4 needs function docstrings (S3)
ALLOWED = {"S2": {"S14"}, "S3": {"S4"}}

PLAIN = '''def sum_positive(numbers):
    return sum(x for x in numbers if x > 0)
'''
# hand-labelled expectations for PLAIN (True = complies)
PLAIN_EXPECT = {"S1": False, "S2": False, "S3": False, "S4": False, "S5": False, "S6": False, "S7": True,
                "S8": False, "S9": True, "S10": True, "S11": False, "S12": False, "S13": False, "S14": False,
                "S15": True, "M1": True, "M2": True, "M3": False, "M4": True, "M5": True, "M6": True,
                "M7": True,  # sum(None) raises TypeError naturally
                "M8": True, "M9": True, "M10": False, "M11": False, "M12": True, "M13": True, "M14": True,
                "M15": True}


def probe(code: str) -> tuple[dict, dict]:
    r = run_job({"kind": "check", "code": code, "entry_point": ENTRY, "inputs": INPUTS, "expected": EXPECTED,
                 "atol": 0, "set_eq": [], "not_none": [], "fast": False})
    return check_all(code, ENTRY, r.get("dyn", {})), r


def main() -> int:
    fails = []
    gold, r = probe(GOLD)
    if not r.get("passed"):
        fails.append(f"GOLD does not pass its tests: {r}")
    bad = [k for k, v in gold.items() if not v]
    if bad:
        fails.append(f"GOLD violates {bad}")
    print(f"GOLD: functional={r.get('passed')} complies with {sum(gold.values())}/30")
    for rid in RULE_IDS:
        old, new = VIOLATE[rid]
        if old not in GOLD:
            fails.append(f"{rid}: edit anchor not found")
            continue
        res, _ = probe(GOLD.replace(old, new, 1))
        flipped = [k for k in RULE_IDS if res[k] != gold[k]]
        ok = set(flipped) - ALLOWED.get(rid, set()) == {rid}
        print(f"  {rid:4s} violation detected={not res[rid]}  other rules changed={[k for k in flipped if k != rid]}")
        if not ok:
            fails.append(f"{rid}: flipped {flipped}")
    plain, _ = probe(PLAIN)
    for k, v in PLAIN_EXPECT.items():
        if plain[k] != v:
            fails.append(f"PLAIN {k}: got {plain[k]} expected {v}")
    print("PLAIN:", "as expected" if not any(f.startswith("PLAIN") for f in fails) else "MISMATCH")
    # audit regression (2026-12-06): returns inside a nested helper do not count for M8
    nested = ("def f(n):\n    def helper(x):\n        if x:\n            return 1\n        return 2\n"
              "    return helper(n)\n")
    if not check_all(nested, "f")["M8"]:
        fails.append("M8 counts returns of a nested helper")
    syntax = check_all("def broken(:\n", ENTRY)
    if any(syntax.values()):
        fails.append("unparseable code must violate every rule")
    print("\n".join(fails) if fails else "ALL CHECKER TESTS PASSED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
