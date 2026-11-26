"""Step 4: run the AI's code in a locked room.

The AI's code is untrusted. Three layers keep it contained:

1. STATIC CHECK, before running: the code is parsed (not run) and rejected if it imports anything
   outside a short allow-list, calls eval/exec/open, touches double-underscore internals, or uses
   pandas' file functions (read_csv, to_csv ...).
2. SEPARATE PROCESS on a COPY of the data, with a time limit and an empty environment
   (so the code can't see GEMINI_API_KEY or anything else).
3. OS SANDBOX on macOS (`sandbox-exec`): no network at all, and it can only write inside its own
   temporary folder. (In Chunk 3, Docker does the same job on any OS.)

The worst AI code can do is fail, and a failure is just another error to send to the repair loop.
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from onboarding_agent.common import read_csv_raw

ALLOWED_IMPORTS = {"pandas", "numpy", "re", "datetime", "math", "collections", "itertools", "functools",
                   "string", "decimal", "unicodedata", "json", "onboarding_agent", "onboarding_agent.cleaners"}
BANNED_CALLS = {"eval", "exec", "compile", "open", "__import__", "input", "breakpoint", "globals", "locals",
                "vars", "getattr", "setattr", "delattr", "exit", "quit", "help", "memoryview"}
# reaching the operating system through another module, e.g. pd.io.common.os.system(...)
BANNED_ATTRS = {"os", "sys", "subprocess", "system", "popen", "environ", "builtins", "importlib", "ctypes",
                "socket", "shutil", "pathlib", "urllib", "request", "spawn", "fork", "kill", "remove", "unlink"}
BANNED_ATTR_PREFIXES = ("read_", "to_csv", "to_json", "to_pickle", "to_parquet", "to_excel", "to_sql", "to_html",
                        "to_feather", "to_hdf", "to_clipboard", "to_stata", "to_markdown", "to_latex", "to_xml")


@dataclass
class RunResult:
    ok: bool
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    report: dict = field(default_factory=dict)
    error: str = ""          # what went wrong, in words the AI can act on
    stage: str = ""          # "static_check" | "runtime" | "timeout" | "contract"
    seconds: float = 0.0


def static_check(code: str) -> list[str]:
    """Problems found by reading the code without running it. Empty list = OK."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"syntax error on line {e.lineno}: {e.msg}"]
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in ALLOWED_IMPORTS:
                    problems.append(f"line {node.lineno}: import {a.name} is not allowed")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod not in ALLOWED_IMPORTS:
                problems.append(f"line {node.lineno}: from {mod} import ... is not allowed")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in BANNED_CALLS:
            problems.append(f"line {node.lineno}: {node.func.id}() is not allowed")
        elif isinstance(node, ast.Name) and (node.id in BANNED_CALLS or node.id.startswith("__")):
            problems.append(f"line {node.lineno}: {node.id} is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr in BANNED_ATTRS:
                problems.append(f"line {node.lineno}: access to .{node.attr} is not allowed")
            elif node.attr.startswith(BANNED_ATTR_PREFIXES):
                problems.append(f"line {node.lineno}: .{node.attr}() (file access) is not allowed")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "clean" for n in tree.body):
        problems.append("no top-level function named clean(tables)")
    return sorted(set(problems))


RUNNER = r'''
import json, sys, traceback, importlib.util
import pandas as pd
work = sys.argv[1]
def fail(stage, msg):
    open(work + "/error.json", "w").write(json.dumps({"stage": stage, "error": msg}))
    sys.exit(1)
tables = {t: pd.read_csv(f"{work}/in/{t}.csv", dtype=str, keep_default_na=False, na_filter=False)
          for t in ("customers", "orders")}
try:
    spec = importlib.util.spec_from_file_location("ai_code", work + "/ai_code.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    result = mod.clean(tables)
except Exception as e:
    # show the AI's OWN lines (not pandas internals) and the actual error
    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith("ai_code.py")]
    where = "\n".join(f"  line {f.lineno}, in {f.name}: {f.line}" for f in frames[-4:])
    what = "".join(traceback.format_exception_only(type(e), e)).strip()
    fail("runtime", f"{what}\nWhere (your code):\n{where or '  (inside clean)'}")
if not (isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], dict)):
    fail("contract", "clean() must return (out, report) where out is a dict of DataFrames")
out, report = result
for t in ("customers", "orders"):
    df = out.get(t)
    if not isinstance(df, pd.DataFrame):
        fail("contract", f"out[{t!r}] is missing or not a DataFrame")
    df.astype(object).where(df.notna(), "").astype(str).to_csv(f"{work}/out/{t}.csv", index=False)
try:
    open(work + "/out/report.json", "w").write(json.dumps(report, default=str))
except Exception as e:
    fail("contract", f"report is not JSON-serialisable: {e}")
'''


def _sandbox_cmd(work: Path) -> list[str]:
    """macOS: no network; write only in `work`; read nothing in the home folder except
    the project's Python environment and helper library (so not .env, not ~/.ssh ...)."""
    if sys.platform.startswith("linux"):
        return _linux_no_network()
    exe = shutil.which("sandbox-exec")
    if not exe or sys.platform != "darwin":
        return []
    from onboarding_agent.common import ROOT
    home = Path.home().resolve()
    profile = (
        '(version 1)(allow default)(deny network*)'
        f'(deny file-write*)(allow file-write* (subpath "{work}") (literal "/dev/null"))'
        # file NAMES can still be looked up (Python needs that to start); file CONTENTS can't be read
        f'(deny file-read-data (subpath "{home}"))'
        f'(allow file-read-data (subpath "{work}") (subpath "{ROOT / ".venv"}") (subpath "{ROOT / "src"}"))'
    )
    return [exe, "-p", profile]


_UNSHARE: list[list[str]] = []


def _linux_no_network() -> list[str]:
    """Linux (e.g. Kaggle): run in a new, empty network namespace if allowed (`unshare -n`)."""
    if not _UNSHARE:
        exe = shutil.which("unshare")
        ok = False
        if exe:
            try:
                ok = subprocess.run([exe, "-n", "true"], capture_output=True, timeout=10).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                ok = False
        _UNSHARE.append([exe, "-n"] if ok else [])
    return _UNSHARE[0]


def run_code(code: str, messy: dict[str, pd.DataFrame], timeout: int = 120) -> RunResult:
    problems = static_check(code)
    if problems:
        return RunResult(False, error="The code was rejected before running:\n- " + "\n- ".join(problems),
                         stage="static_check")
    import time
    work = Path(tempfile.mkdtemp(prefix="oa_sandbox_")).resolve()
    try:
        (work / "in").mkdir()
        (work / "out").mkdir()
        for t, df in messy.items():
            df.to_csv(work / "in" / f"{t}.csv", index=False)       # a COPY of the data
        (work / "ai_code.py").write_text(code)
        (work / "runner.py").write_text(RUNNER)
        cmd = _sandbox_cmd(work) + [sys.executable, "-I", "-B", str(work / "runner.py"), str(work)]
        env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "PYTHONDONTWRITEBYTECODE": "1"}
        start = time.time()
        try:
            proc = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return RunResult(False, error=f"The code took longer than {timeout} s and was stopped. "
                                          "Avoid slow row-by-row loops over large data where possible.",
                             stage="timeout", seconds=timeout)
        seconds = round(time.time() - start, 2)
        if (work / "error.json").exists():
            e = json.loads((work / "error.json").read_text())
            return RunResult(False, error=e["error"], stage=e["stage"], seconds=seconds)
        if proc.returncode != 0:
            return RunResult(False, error=(proc.stderr or "unknown failure")[-2000:], stage="runtime", seconds=seconds)
        tables = {t: read_csv_raw(work / "out" / f"{t}.csv") for t in ("customers", "orders")}
        report = json.loads((work / "out" / "report.json").read_text())
        return RunResult(True, tables=tables, report=report, seconds=seconds)
    finally:
        shutil.rmtree(work, ignore_errors=True)
