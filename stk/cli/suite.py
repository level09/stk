"""Running the app's tests, one process per test module."""

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import click

from stk.cli.base import app_root, console

NO_TESTS = 5  # unittest's exit code when a module holds no tests


@click.command("test")
@click.option(
    "-j",
    "--jobs",
    type=click.IntRange(min=1),
    default=os.cpu_count(),
    show_default="CPU count",
    help="Test modules to run at once, each in its own process.",
)
@click.argument("modules", nargs=-1)
def test(jobs, modules):
    """Run the app's tests, modules split across processes (all of tests/ by default).

    Each module runs `python -m unittest` in its own process, so modules must not
    share state: a test that needs the database gets its own (`stk.testing`).
    """
    root = app_root()
    if not modules:
        # ponytail: file size stands in for duration, so the longest modules
        # start first; record durations if one module still finishes last.
        files = sorted(
            (root / "tests").rglob("test_*.py"), key=lambda p: -p.stat().st_size
        )
        modules = [
            ".".join(path.relative_to(root).with_suffix("").parts) for path in files
        ]
    if not modules:
        raise click.ClickException(f"no test modules in {root / 'tests'}")

    def run(module):
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-m", "unittest", module],
            cwd=root,
            capture_output=True,
            text=True,
        )
        return module, result, time.monotonic() - started

    started = time.monotonic()
    failed, ran = [], 0
    with ThreadPoolExecutor(jobs) as pool:
        for future in as_completed([pool.submit(run, m) for m in modules]):
            module, result, seconds = future.result()
            count = re.findall(r"^Ran (\d+) tests?", result.stderr, re.M)
            ran += int(count[-1]) if count else 0
            if result.returncode in (0, NO_TESTS):
                console.print(f"[green]ok[/]   {module} ({seconds:.1f}s)")
                continue
            failed.append(module)
            console.print(f"[red]FAIL[/] {module} ({seconds:.1f}s)")
            console.print(result.stdout + result.stderr, markup=False, highlight=False)

    elapsed = time.monotonic() - started
    summary = f"{ran} tests in {len(modules)} modules, {elapsed:.1f}s on {jobs} jobs"
    if failed:
        console.print(f"[red]{len(failed)} failed[/]: {' '.join(failed)}; {summary}")
        raise SystemExit(1)
    console.print(f"[green]passed[/]: {summary}")
