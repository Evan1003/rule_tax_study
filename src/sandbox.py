"""Cross-platform execution sandbox (EvalPlus' own sandbox needs the Unix-only `resource` module).

Each job runs in a fresh `python -I` subprocess with a wall-clock timeout, a temporary
working directory, stdin closed and stdout/stderr discarded. Inputs/outputs travel as pickles.

The output comparison is copied from `evalplus.eval.unsafe_execute` (v0.3.1), including its
MBPP special oracles, so `pass` means exactly "passes MBPP+ base + plus tests".

Two job kinds:
  * "gen"   -- run the canonical solution and return its outputs (ground truth)
  * "check" -- run a candidate: functional tests + dynamic rule probes (M6, M7, M11)
"""

from __future__ import annotations

import os
import pickle
import subprocess
import sys
import tempfile
from pathlib import Path

WORKER = Path(__file__).resolve()


# ----------------------------------------------------------------------------- worker side
def _worker(job_path: str, out_path: str) -> None:  # pragma: no cover - runs in subprocess
    import copy
    import io
    import contextlib
    import math

    import numpy as np

    job = pickle.loads(Path(job_path).read_bytes())
    res: dict = {"load_ok": False}
    sink = io.StringIO()

    def save():
        Path(out_path).write_bytes(pickle.dumps(res))

    try:
        g: dict = {"__name__": "candidate"}  # not "__main__": a main-guard block must not run
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            exec(compile(job["code"], "<candidate>", "exec"), g)
        fn = g[job["entry_point"]]
        res["load_ok"] = True
    except BaseException as e:  # noqa: BLE001
        res["error"] = f"load: {type(e).__name__}: {e}"[:300]
        save()
        return

    if job["kind"] == "gen":
        outs = []
        for inp in job["inputs"]:
            with contextlib.redirect_stdout(sink):
                outs.append(fn(*copy.deepcopy(inp)))
        res["outputs"] = outs
        save()
        return

    # ---- functional tests (EvalPlus semantics) ----
    ep, atol0, ds = job["entry_point"], job["atol"], "mbpp"
    set_eq, not_none = job["set_eq"], job["not_none"]

    def is_floats(x) -> bool:
        if isinstance(x, float):
            return True
        if isinstance(x, (list, tuple)) and x:
            return all(isinstance(i, float) for i in x)
        if isinstance(x, np.ndarray):
            return x.dtype in (np.float64, np.float32)
        return False

    n_pass, first_fail = 0, None
    for i, (inp, exp) in enumerate(zip(job["inputs"], job["expected"])):
        atol = atol0
        try:
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                out = fn(*copy.deepcopy(inp))
            exact = out == exp
            if ds == "mbpp":
                if ep in set_eq:
                    exact = set(out) == set(exp)
                elif ep in not_none:
                    exact = (out == exp) if isinstance(out, bool) else (exp == (out is not None))
            if atol == 0 and is_floats(exp):
                atol = 1e-6
            if not exact and atol != 0:
                assert type(out) == type(exp)  # noqa: E721
                if isinstance(exp, (list, tuple)):
                    assert len(out) == len(exp)
                assert np.allclose(out, exp, rtol=1e-07, atol=atol)
            else:
                assert exact
            n_pass += 1
        except BaseException as e:  # noqa: BLE001
            if first_fail is None:
                first_fail = (i, f"{type(e).__name__}: {e}"[:200])
            if job.get("fast"):
                break
    res.update(n_pass=n_pass, n_total=len(job["inputs"]), first_fail=first_fail,
               passed=(n_pass == len(job["inputs"])))

    # ---- dynamic rule probes on the first few base inputs ----
    probes = job["inputs"][:3]
    dyn = {}
    # M6: arguments must not be mutated
    ok = True
    for inp in probes:
        a = copy.deepcopy(inp)
        try:
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                fn(*a)
        except BaseException:  # noqa: BLE001
            pass
        try:
            if a != inp:
                ok = False
        except BaseException:  # noqa: BLE001
            ok = False
    dyn["M6"] = ok
    # M7: first argument of the wrong type (None) -> TypeError
    inp = copy.deepcopy(probes[0]) if probes else []
    args = [None] + list(inp[1:]) if inp else [None]
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            fn(*args)
        dyn["M7"] = False
    except TypeError:
        dyn["M7"] = True
    except BaseException:  # noqa: BLE001
        dyn["M7"] = False
    # M11: the function accepts strict=False as a keyword argument and still works
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            fn(*copy.deepcopy(probes[0]), strict=False)
        dyn["M11"] = True
    except BaseException:  # noqa: BLE001
        dyn["M11"] = False
    res["dyn"] = dyn
    save()


# ----------------------------------------------------------------------------- parent side
def run_job(job: dict, timeout: float = 30.0) -> dict:
    with tempfile.TemporaryDirectory() as td:
        jp, op = Path(td) / "job.pkl", Path(td) / "out.pkl"
        jp.write_bytes(pickle.dumps(job))
        try:
            subprocess.run([sys.executable, "-I", str(WORKER), str(jp), str(op)], cwd=td,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=timeout, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        except subprocess.TimeoutExpired:
            return {"load_ok": None, "timeout": True, "passed": False}
        if not op.exists():
            return {"load_ok": None, "crashed": True, "passed": False}
        return pickle.loads(op.read_bytes())


if __name__ == "__main__":
    _worker(sys.argv[1], sys.argv[2])
