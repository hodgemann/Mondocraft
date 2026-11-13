#!/usr/bin/env python3
"""Run Mondocraft's tests, skipping each test whose covered code is unchanged since its last pass.

Usage (from the repository root):
    python3 tools/run_tests.py          # run only tests affected by changes
    python3 tools/run_tests.py --all    # run every test and refresh the record
    python3 tools/run_tests.py -v       # list each test as it runs

How it decides:
- Python tests (tests/test_*.py) run one by one under sys.monitoring. For each test it records
  which repository functions ran (including server threads), which repository files it read,
  and the import-time and class-setup code it relied on. A function's fingerprint is its AST
  (comments, blank lines and line shifts do not count); each file's module-level code
  (imports, constants, class bodies, signatures, decorators) is one more fingerprint.
- A test that starts a subprocess depends on every repository .py file.
- Node tests (tests/test_*.js) run per file; each depends on its own text and the
  repository files it require()s.
- Only passes are recorded, so failed or new tests always run. Changing this script runs all.
The record lives in .test_cache.json (git-ignored). Delete it or pass --all to start fresh.
"""
import argparse
import ast
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
CACHE = ROOT / ".test_cache.json"
SELF = Path(__file__).resolve()
ROOT_PREFIX = str(ROOT) + os.sep
SKIP_PARTS = {"__pycache__", ".git", "secrets", "downloads", "ref_cache"}


def sha(data):
    return hashlib.sha256(data).hexdigest()[:20]


def rel(path):
    """Repository-relative path for a tracked file, or None when the file is not tracked."""
    try:
        p = os.path.abspath(os.fspath(path))
    except TypeError:
        return None
    if not p.startswith(ROOT_PREFIX) or p == str(SELF) or p == str(CACHE):
        return None
    r = p[len(ROOT_PREFIX):]
    if SKIP_PARTS.intersection(Path(r).parts):
        return None
    return r


# ---------------------------------------------------------------- fingerprints

_py_units = {}


def py_units(relpath):
    """{unit name: fingerprint} for a Python file; units are dotted def names plus '<module>'."""
    if relpath in _py_units:
        return _py_units[relpath]
    units = {}
    try:
        tree = ast.parse((ROOT / relpath).read_bytes())
    except (OSError, SyntaxError, ValueError):
        _py_units[relpath] = units
        return units
    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                units[name] = sha(ast.dump(child).encode())
                walk(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)

    class DropDefs(ast.NodeTransformer):
        # Defs have their own units, so adding or editing one leaves '<module>' unchanged.
        def visit_FunctionDef(self, node):
            return None

        visit_AsyncFunctionDef = visit_FunctionDef

        def generic_visit(self, node):
            super().generic_visit(node)
            if hasattr(node, "body") and isinstance(node.body, list) and not node.body:
                node.body = [ast.Pass()]
            return node

    walk(tree, "")
    units["<module>"] = sha(ast.dump(DropDefs().visit(copy.deepcopy(tree))).encode())
    _py_units[relpath] = units
    return units


def unit_for(relpath, qualname):
    """Map a code object's qualname to the innermost enclosing def unit."""
    units = py_units(relpath)
    parts = [p for p in qualname.split(".") if p != "<locals>"]
    for n in range(len(parts), 0, -1):
        name = ".".join(parts[:n])
        if name in units and name != "<module>":
            return name
    return "<module>"


_file_shas = {}


def file_sha(relpath):
    if relpath not in _file_shas:
        try:
            _file_shas[relpath] = sha((ROOT / relpath).read_bytes())
        except OSError:
            _file_shas[relpath] = None
    return _file_shas[relpath]


def all_py_files():
    out = []
    for p in ROOT.rglob("*.py"):
        r = rel(p)
        if r:
            out.append(r)
    return sorted(out)


def is_stale(entry):
    for key, old in entry.get("units", {}).items():
        relpath, _, unit = key.partition("::")
        if py_units(relpath).get(unit) != old:
            return True
    return any(file_sha(r) != old for r, old in entry.get("files", {}).items())


# ---------------------------------------------------------------- tracking

class Tracker:
    """Collects repository code units run and files read, between calls to take()."""

    def __init__(self):
        self.lock = threading.Lock()
        self.code = set()
        self.files = set()
        self.subprocess = False
        mon = sys.monitoring
        self.tool = mon.COVERAGE_ID
        mon.use_tool_id(self.tool, "mondocraft-run-tests")
        mon.register_callback(self.tool, mon.events.PY_START, self._on_start)
        mon.set_events(self.tool, mon.events.PY_START)
        sys.addaudithook(self._on_audit)

    def _on_start(self, code, offset):
        r = rel(code.co_filename) if code.co_filename.startswith(ROOT_PREFIX) else None
        if r and r.endswith(".py"):
            with self.lock:
                self.code.add((r, code.co_qualname))
        return sys.monitoring.DISABLE

    def _on_audit(self, event, args):
        if event == "open":
            path, mode = args[0], args[1]
            if isinstance(path, int) or (isinstance(mode, str) and "r" not in mode and "+" not in mode):
                return
            r = rel(path)
            if r and not r.endswith(".py") and (ROOT / r).is_file():
                with self.lock:
                    self.files.add(r)
        elif event == "subprocess.Popen":
            self.subprocess = True

    def take(self):
        with self.lock:
            out = (self.code, self.files, self.subprocess)
            self.code, self.files, self.subprocess = set(), set(), False
        sys.monitoring.restart_events()
        return out

    def close(self):
        sys.monitoring.set_events(self.tool, 0)
        sys.monitoring.free_tool_id(self.tool)


class Deps:
    def __init__(self):
        self.code, self.files, self.subprocess = set(), set(), False

    def add(self, taken):
        code, files, sub = taken
        self.code |= code
        self.files |= files
        self.subprocess |= sub
        return self

    def record(self, *others):
        code, files, sub = set(self.code), set(self.files), self.subprocess
        for o in others:
            code |= o.code
            files |= o.files
            sub |= o.subprocess
        units = {}
        for relpath, qualname in code:
            for unit in ("<module>", unit_for(relpath, qualname)):
                fp = py_units(relpath).get(unit)
                if fp is not None:
                    units[f"{relpath}::{unit}"] = fp
        file_fps = {r: file_sha(r) for r in files}
        if sub:
            file_fps.update({r: file_sha(r) for r in all_py_files()})
        return {"units": dict(sorted(units.items())), "files": dict(sorted(file_fps.items()))}


def make_result_class(tracker, per_test, failed, gaps):
    class TrackingResult(unittest.TextTestResult):
        def startTest(self, test):
            gap = tracker.take()
            cls = type(test)
            last = gaps.get("_last")
            if last is not cls:
                if last is not None:
                    gaps.setdefault(last, Deps()).add(gap)  # previous class teardown
                gaps.setdefault(cls, Deps()).add(gap)  # this class setup
                gaps["_last"] = cls
            super().startTest(test)

        def stopTest(self, test):
            per_test.setdefault(test.id(), Deps()).add(tracker.take())
            super().stopTest(test)

        def addError(self, test, err):
            failed.add(test.id())
            super().addError(test, err)

        def addFailure(self, test, err):
            failed.add(test.id())
            super().addFailure(test, err)

        def addSubTest(self, test, subtest, err):
            if err is not None:
                failed.add(test.id())
            super().addSubTest(test, subtest, err)

        def addSkip(self, test, reason):
            failed.add(test.id())  # not a pass: keep it out of the record
            super().addSkip(test, reason)

        def addUnexpectedSuccess(self, test):
            failed.add(test.id())
            super().addUnexpectedSuccess(test)

    return TrackingResult


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


# ---------------------------------------------------------------- runners

def run_python(cache, run_all, verbosity):
    sys.path[:0] = [str(ROOT), str(TESTS)]
    os.chdir(ROOT)
    tracker = Tracker()
    tracker.take()
    suite = unittest.defaultTestLoader.discover(str(TESTS), pattern="test_*.py", top_level_dir=str(TESTS))
    load = Deps().add(tracker.take())
    tests = list(flatten(suite))
    known = {t.id() for t in tests}
    stale = [t for t in tests if run_all or t.id() not in cache or is_stale(cache[t.id()])]
    for tid in list(cache):
        if not tid.startswith("node:") and tid not in known:
            del cache[tid]
    skipped = len(tests) - len(stale)
    if not stale:
        tracker.close()
        print(f"Python: all {len(tests)} tests unchanged since their last pass.")
        return True
    per_test, failed, gaps = {}, set(), {}
    runner = unittest.TextTestRunner(verbosity=verbosity, resultclass=make_result_class(tracker, per_test, failed, gaps))
    result = runner.run(unittest.TestSuite(stale))
    last = gaps.get("_last")
    if last is not None:
        gaps.setdefault(last, Deps()).add(tracker.take())  # final class teardown
    tracker.close()
    for test in stale:
        tid = test.id()
        if tid in per_test and tid not in failed:
            cache[tid] = per_test[tid].record(load, gaps.get(type(test), Deps()))
        else:
            cache.pop(tid, None)
    print(f"Python: ran {len(stale)}, skipped {skipped} unchanged.")
    return result.wasSuccessful()


REQUIRE = re.compile(r"""require\(\s*['"](\.{1,2}/[^'"]+)['"]\s*\)""")


def js_deps(path, seen=None):
    seen = set() if seen is None else seen
    r = rel(path)
    if not r or r in seen:
        return seen
    seen.add(r)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return seen
    for spec in REQUIRE.findall(text):
        target = (Path(path).parent / spec).resolve()
        for cand in (target, target.with_name(target.name + ".js"), target / "index.js"):
            if cand.is_file():
                js_deps(cand, seen)
                break
    return seen


def run_node(cache, run_all):
    files = sorted(TESTS.glob("test_*.js"))
    for key in list(cache):
        if key.startswith("node:") and not (ROOT / key[5:]).is_file():
            del cache[key]
    ok, ran = True, 0
    for f in files:
        key = "node:" + rel(f)
        if not run_all and key in cache and not is_stale(cache[key]):
            continue
        ran += 1
        deps = sorted(js_deps(f))
        proc = subprocess.run(["node", "--test", str(f)], cwd=ROOT, capture_output=True, text=True)
        if proc.returncode == 0:
            cache[key] = {"files": {r: file_sha(r) for r in deps}}
        else:
            ok = False
            cache.pop(key, None)
            sys.stdout.write(proc.stdout + proc.stderr)
    print(f"Node: ran {ran} file(s), skipped {len(files) - ran} unchanged.")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--all", action="store_true", help="run every test and refresh the record")
    ap.add_argument("-v", "--verbose", action="store_true", help="list each test as it runs")
    args = ap.parse_args()
    started = time.monotonic()
    runner_fp = f"{sha(SELF.read_bytes())}:{sys.version_info[:2]}"
    try:
        data = json.loads(CACHE.read_text())
        cache = data["tests"] if data.get("runner") == runner_fp else {}
    except (OSError, ValueError, KeyError):
        cache = {}
    py_ok = run_python(cache, args.all, 2 if args.verbose else 1)
    node_ok = run_node(cache, args.all)
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"runner": runner_fp, "tests": cache}, indent=1, sort_keys=True))
    tmp.replace(CACHE)
    print(f"Done in {time.monotonic() - started:.1f}s.")
    return 0 if py_ok and node_ok else 1


if __name__ == "__main__":
    sys.exit(main())
