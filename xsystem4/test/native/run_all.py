#!/usr/bin/env python3
"""Run the native regression tests, one process per module, several at a time.

    python3 xsystem4/test/native/run_all.py                  # everything
    python3 xsystem4/test/native/run_all.py sync cg_decoder  # modules whose name contains a word

A failing test fails the run unless known_failures.txt lists it, and a listed test that passes
fails it too, so that its line gets deleted. The list is empty: repair the test, or the code,
instead of adding a line.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
KNOWN_FAILURES = HERE / "known_failures.txt"
MODULE_TIMEOUT = 900


class RecordingResult(unittest.TextTestResult):
    """Collects the ids of failed tests; a failing subtest counts as its test."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.failed: set[str] = set()

    def addError(self, test, err) -> None:
        super().addError(test, err)
        self.failed.add(test.id())

    def addFailure(self, test, err) -> None:
        super().addFailure(test, err)
        self.failed.add(test.id())

    def addSubTest(self, test, subtest, err) -> None:
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.failed.add(test.id())


def run_child(module: str, report: str) -> None:
    sys.path.insert(0, str(HERE))
    suite = unittest.defaultTestLoader.loadTestsFromName(module)
    result = unittest.TextTestRunner(resultclass=RecordingResult).run(suite)
    Path(report).write_text(json.dumps({
        "ran": result.testsRun, "skipped": len(result.skipped), "failed": sorted(result.failed),
    }), encoding="utf-8")


def run_module(module: str) -> dict:
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as td:
        report = Path(td) / "report.json"
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--child", module, str(report)],
                cwd=HERE.parents[2], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", timeout=MODULE_TIMEOUT,
            )
            output = proc.stdout
        except subprocess.TimeoutExpired as err:
            output = f"{err.stdout or ''}\nTimed out after {MODULE_TIMEOUT} seconds"
        if report.is_file():
            result = json.loads(report.read_text(encoding="utf-8"))
        else:  # Crashed or timed out before it could report.
            result = {"ran": 0, "skipped": 0, "failed": [module]}
    return {**result, "module": module, "output": output, "seconds": time.monotonic() - start}


def read_known_failures() -> set[str]:
    lines = (line.split("#", 1)[0].strip() for line in KNOWN_FAILURES.read_text(encoding="utf-8").splitlines())
    return {line for line in lines if line}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("words", nargs="*", help="only run modules whose name contains one of these")
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()

    # Long files tend to take the longest; start them first so that they do not trail at the end.
    files = sorted(HERE.glob("test_*.py"), key=lambda path: -path.stat().st_size)
    modules = [path.stem for path in files if not args.words or any(word in path.stem for word in args.words)]
    if not modules:
        parser.error("no test module matches")

    known = read_known_failures()
    failed: dict[str, dict] = {}
    ran = skipped = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = [pool.submit(run_module, module) for module in modules]
        for done, future in enumerate(as_completed(futures), 1):
            result = future.result()
            ran += result["ran"]
            skipped += result["skipped"]
            failed.update(dict.fromkeys(result["failed"], result))
            new = sorted(set(result["failed"]) - known)
            print(f"[{done}/{len(modules)}] {'FAIL' if new else 'ok  '} {result['module']} "
                  f"({result['ran']} tests, {result['seconds']:.0f}s)", flush=True)
            if new:
                print(result["output"], flush=True)

    new_failures = sorted(failed.keys() - known)
    # Ids look like "module.Class.test", or "setUpClass (module.Class)" when a fixture failed.
    ran_modules = set(modules)
    now_passing = sorted(name for name in known - failed.keys()
                         if name.rpartition("(")[2].split(".", 1)[0] in ran_modules)
    print(f"\n{ran} tests in {len(modules)} modules: {len(new_failures)} new failures, "
          f"{len(failed) - len(new_failures)} known failures, {skipped} skipped")
    if new_failures:
        print("\nNew failures:\n  " + "\n  ".join(new_failures))
    if now_passing:
        print(f"\nThese pass now; delete them from {KNOWN_FAILURES.name}:\n  " + "\n  ".join(now_passing))
    return 1 if new_failures or now_passing else 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        run_child(sys.argv[2], sys.argv[3])
    else:
        sys.exit(main())
