"""Benchmark: can a coding agent finish real tickets in a fresh stk app?

Each task is a ticket (instruction.md) with one requirement it never states
but stk's rules imply, and hidden checks (hidden_test.py) the agent never sees.
A run builds this checkout's wheel, makes a fresh app with a notes module per
task, lets the agent work, then copies the hidden checks in and grades:
required checks are the hidden test, `stk verify`, the app's own tests, and
`stk smoke` (every page renders in a real browser).

    uv run python bench/run.py --mode oracle    # each solution.patch passes
    uv run python bench/run.py --mode noop      # the untouched app fails
    uv run python bench/run.py                  # the agent (claude -p)
    uv run python bench/run.py --bare           # agent without stk's CLAUDE.md and skills

Results append to bench/results.jsonl with digests of the task files and the
stk commit, so a score always says what it measured.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

BENCH = Path(__file__).resolve().parent
REPO = BENCH.parent
TASKS = BENCH / "tasks"
AGENT = (
    "claude -p {prompt} --output-format json "
    "--allowedTools Bash,Edit,Write,Read,Glob,Grep,TodoWrite"
)
AGENT_FILES = ["CLAUDE.md", "AGENTS.md", ".claude", ".agents"]


def sh(command, cwd, timeout=900, check=True):
    # The harness's own virtualenv must not leak into the app's uv commands.
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    result = subprocess.run(
        command,
        cwd=cwd,
        shell=isinstance(command, str),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    if check and result.returncode:
        raise RuntimeError(f"{command} failed:\n{result.stdout}\n{result.stderr}")
    return result


def digest(task):
    files = sorted(p for p in task.rglob("*") if p.is_file())
    h = hashlib.sha256()
    for path in files:
        h.update(path.relative_to(task).as_posix().encode() + path.read_bytes())
    return h.hexdigest()[:16]


def make_app(work, wheel, bare):
    sh(
        [
            "uv",
            "run",
            "--quiet",
            "--with",
            str(wheel),
            "stk",
            "init",
            "shop",
            "--source",
            str(wheel),
        ],
        work,
    )
    app = work / "shop"
    sh("uv sync -q && uv run stk new note", app)
    # A fixed revision id, so a solution's migration can name it as its parent.
    note = next((app / "shop" / "migrations").glob("*_add_note.py"))
    text = note.read_text()
    revision = re.search(r'^revision = "(\w+)"', text, re.M).group(1)
    note.with_name("bench_note_add_note.py").write_text(
        text.replace(revision, "bench_note")
    )
    note.unlink()
    for database in app.rglob("instance/*.db"):  # stk new applied the old id
        database.unlink()
    sh("uv run stk db upgrade", app)
    if bare:
        for name in AGENT_FILES:
            path = app / name
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.exists():
                shutil.rmtree(path)
    sh("git init -q && git add -A && git commit -qm base", app)
    return app


def grade(app, task):
    """The app's own checks first, then the hidden ones copied in and removed."""
    results, log = {}, {}

    def check(name, command, cwd=app):
        result = sh(command, cwd, check=False)
        results[name] = result.returncode == 0
        log[name] = (result.stdout + result.stderr)[-3000:]

    check("verify", "uv run stk verify --json")
    check("app tests", "uv run stk test")
    check("smoke", "uv run stk smoke --json")  # pages render, in both themes
    tests = app / "tests"
    copied = {
        tests / "bench_common.py": BENCH / "bench_common.py",
        tests / "bench_browser.py": BENCH / "bench_browser.py",
        tests / "bench_hidden.py": task / "hidden_test.py",
    }
    for target, source in copied.items():
        shutil.copy(source, target)
    check(
        "hidden", f"PYTHONPATH={app} uv run python -m unittest -v bench_hidden", tests
    )
    for target in copied:
        target.unlink()
    return results, log


def run_task(task, args, wheel, root):
    work = Path(tempfile.mkdtemp(prefix=f"{task.name}-", dir=root))
    started = time.monotonic()
    record = {"task": task.name, "mode": args.mode, "bare": args.bare}
    app = make_app(work, wheel, args.bare)
    if args.mode == "oracle":
        sh(["git", "apply", str(task / "solution.patch")], app)
    elif args.mode == "agent":
        prompt = (task / "instruction.md").read_text()
        command = args.agent.format(prompt=shlex.quote(prompt))
        if args.model and args.agent == AGENT:
            command += f" --model {shlex.quote(args.model)}"
        try:
            result = sh(command, app, timeout=args.timeout, check=False)
            record["agent_exit"] = result.returncode
            try:
                out = json.loads(result.stdout)
                if isinstance(out, list):  # verbose: every event, the result last
                    out = out[-1]
                record["cost_usd"] = out.get("total_cost_usd")
                record["turns"] = out.get("num_turns")
                record["agent_models"] = sorted(out.get("modelUsage") or {})
            except json.JSONDecodeError:
                pass
        except subprocess.TimeoutExpired:
            record["agent_exit"] = "timeout"
        (work / "agent.diff").write_text(
            sh(
                "git add -A && git diff --cached && git reset -q", app, check=False
            ).stdout
        )
    checks, log = grade(app, task)
    record.update(
        checks=checks,
        passed=all(checks.values()),
        seconds=round(time.monotonic() - started),
    )
    (work / "grade.log").write_text(json.dumps(log, indent=1))
    # Each folder holds a whole virtualenv: keep only the surprises to inspect.
    if record["passed"] == (args.mode != "noop"):
        shutil.rmtree(work)
        return record, ""
    return record, work


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mode", choices=["agent", "oracle", "noop"], default="agent")
    parser.add_argument("--bare", action="store_true", help="remove stk's agent files")
    parser.add_argument("--tasks", help="comma-separated task names (default: all)")
    parser.add_argument("--agent", default=AGENT, help="command; {prompt} is quoted in")
    parser.add_argument(
        "--model", help="passed to claude and recorded, e.g. claude-opus-5-5"
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("-j", "--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1800, help="agent seconds")
    args = parser.parse_args()

    names = (
        args.tasks.split(",")
        if args.tasks
        else sorted(p.name for p in TASKS.iterdir() if p.is_dir())
    )
    tasks = [TASKS / name for name in names] * args.repeat
    root = Path(tempfile.mkdtemp(prefix="stk-bench-"))
    sh(["uv", "build", "-q", "--wheel", "-o", str(root / "wheel")], REPO)
    wheel = next((root / "wheel").glob("*.whl"))
    commit = sh("git rev-parse --short HEAD", REPO).stdout.strip()
    dirty = bool(sh("git status --porcelain", REPO).stdout.strip())
    stamp = datetime.now(UTC).isoformat(timespec="seconds")

    with ThreadPoolExecutor(args.jobs) as pool:
        runs = list(pool.map(lambda t: run_task(t, args, wheel, root), tasks))
    # Work folders are printed, not recorded: results.jsonl is committed.
    with (BENCH / "results.jsonl").open("a") as out:
        for record, work in runs:
            task = TASKS / record["task"]
            record.update(
                at=stamp,
                stk=wheel.name.split("-")[1],
                commit=commit,
                dirty=dirty,
                model=args.model,
                digest=digest(task),
            )
            out.write(json.dumps(record) + "\n")
            failed = [name for name, ok in record["checks"].items() if not ok]
            status = "PASS" if record["passed"] else f"FAIL ({', '.join(failed)})"
            print(f"{record['task']:<18} {status:<32} {record['seconds']}s  {work}")
    if not any(work for _, work in runs):
        shutil.rmtree(root)
    passed = sum(record["passed"] for record, _ in runs)
    print(f"\n{passed}/{len(runs)} passed ({args.mode}{', bare' if args.bare else ''})")
    # noop proves the tasks are not already done: every one must fail.
    sys.exit(0 if passed == (0 if args.mode == "noop" else len(runs)) else 1)


if __name__ == "__main__":
    main()
