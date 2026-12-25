"""Agent-facing commands: inspect, verify, smoke, report, shell, scaffold."""

import json
import subprocess
import sys
import time
from pathlib import Path

import click

import stk
from stk.cli.base import cli_app, console
from stk.cli.reports import (
    build_commands_report,
    build_context_report,
    build_project_report_html,
    build_routes_report,
    build_verify_report,
    render_commands_markdown,
)
from stk.cli.smoke import print_smoke_report, run_smoke, smoke_exit_code


@click.group(name="inspect")
def inspect_cmd():
    """Inspect app structure for agents and tooling."""


@inspect_cmd.command("routes")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def inspect_routes(as_json):
    """Inspect registered routes."""
    report = build_routes_report(cli_app())
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return

    for route in report:
        methods = ",".join(route["methods"])
        click.echo(f"{methods:12} {route['rule']} -> {route['endpoint']}")


@inspect_cmd.command("context")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def inspect_context(as_json):
    """Inspect routes and models as one agent-readable contract."""
    report = build_context_report(cli_app())
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return

    click.echo(
        f"Context: {len(report['routes'])} routes, {len(report['models'])} models"
    )


@inspect_cmd.command("commands")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
@click.option("--markdown", is_flag=True, help="Emit the docs CLI reference page.")
def inspect_commands(as_json, markdown):
    """Inspect every stk command and its options."""
    report = build_commands_report(click.get_current_context().find_root())
    if as_json:
        click.echo(json.dumps(report, indent=2))
    elif markdown:
        click.echo(render_commands_markdown(report), nl=False)
    else:
        for command in report:
            click.echo(f"{command['usage']:48} {command['help']}")


def docs_folder() -> Path:
    """stk's docs pages: bundled in the wheel, or the checkout's own."""
    here = Path(__file__).resolve().parents[1]
    for folder in (here / "docs", here.parent / "docs/src/content/docs"):
        if folder.is_dir():
            return folder
    raise click.ClickException("this stk install has no docs: https://docs.stkit.dev")


@click.command()
@click.argument("page", required=False)
def docs(page):
    """stk's docs for this installed version: the pages, or PAGE as Markdown."""
    folder = docs_folder()
    if page:
        path = folder / f"{page.removesuffix('.md')}.md"
        if not path.is_file():
            raise click.ClickException(f"no page {page}; run uv run stk docs")
        click.echo(path.read_text())
        return
    click.echo(
        f"stk {stk.__version__} docs in {folder} (search: rg -uu <pattern> <folder>)\n"
    )
    for path in sorted(folder.glob("*.md")):
        head = path.read_text().split("---")[1]
        meta = dict(
            line.split(": ", 1) for line in head.strip().splitlines() if ": " in line
        )
        description = meta.get("description", "").strip('"')
        click.echo(f"  {path.stem:<16} {description}")


@click.command()
@click.option("-c", "--command", "source", default=None, help="Run code and exit.")
def shell(source):
    """Async REPL with the app, a live DB session, and all models loaded."""
    from stk.shell import run_shell

    run_shell(cli_app(), source)


MARKERS = {"passed": "[green]✓[/]", "failed": "[red]✗[/]", "skipped": "[yellow]-[/]"}


def _print_verify_report(report, detail_lines=5):
    for check in report["checks"]:
        console.print(f"{MARKERS[check['status']]} {check['name']}", highlight=False)
        if check["status"] == "skipped":
            console.print(
                f"    [yellow]did not run: {check['stderr']}[/]", highlight=False
            )
            console.print(f"    [cyan]→ {check['remedy']}[/]", highlight=False)
        if check["status"] != "failed":
            continue
        if "results" in check:
            for result in check["results"]:
                if result["status"] == "failed":
                    console.print(
                        f"    [dim]{result['name']}: {result['detail']}[/]",
                        highlight=False,
                    )
        else:
            output = check["stdout"].strip() or check["stderr"].strip()
            for line in output.splitlines()[-detail_lines:]:
                console.print(f"    [dim]{line}[/]", highlight=False)
        if check["remedy"]:
            console.print(f"    [cyan]→ {check['remedy']}[/]", highlight=False)


@click.command()
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
@click.option(
    "-w", "--watch", is_flag=True, help="Re-run affected checks on every file save."
)
def verify(as_json, watch):
    """Run STK verification checks."""
    if watch:
        _watch_and_verify()
        return

    report = build_verify_report()
    if as_json:
        click.echo(json.dumps(report, indent=2))
    else:
        _print_verify_report(report)
    raise click.exceptions.Exit(0 if report["status"] == "passed" else 1)


def _watch_and_verify(interval=0.5):
    """Verify now, then re-verify whatever the next edit could have broken."""
    from stk.cli import watch as watcher
    from stk.cli.reports import VERIFY_COMMANDS

    root = Path.cwd()
    console.print("[bold]stk verify --watch[/] [dim]ctrl-c to stop[/]\n")
    _print_verify_report(build_verify_report())
    seen = watcher.scan(root)

    while True:
        time.sleep(interval)
        current = watcher.scan(root)
        touched = watcher.changed(seen, current)
        seen = current
        names = watcher.checks_for(touched)
        if not names:
            continue
        shown = ", ".join(
            str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
            for path in touched[:3]
        )
        extra = f" +{len(touched) - 3}" if len(touched) > 3 else ""
        console.print(f"\n[dim]changed:[/] {shown}{extra}")
        commands = [item for item in VERIFY_COMMANDS if item[0] in names]
        _print_verify_report(build_verify_report(commands))


@click.command()
@click.argument("paths", nargs=-1)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def smoke(paths, as_json):
    """Run a real-browser smoke check against a temporary development app.

    With PATHS (e.g. /notes/ /notes/1), only those pages, signed in as an admin:
    a quick look while you work. Without, every page: run that before you finish.
    """
    for path in paths:
        if not path.startswith("/"):
            raise click.BadParameter(f"{path!r} must start with /", param_hint="PATHS")
    try:
        report = run_smoke(paths)
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo(json.dumps(report, indent=2))
    else:
        print_smoke_report(report)
    raise click.exceptions.Exit(smoke_exit_code(report))


# Named `doctor_cmd` because `stk.cli.doctor` is the module that backs it, and
# importing a submodule rebinds that attribute on the package.
@click.command("doctor")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def doctor_cmd(as_json):
    """Report the state of this checkout, and what to run for anything wrong."""
    from stk.cli.doctor import build_doctor_report

    report = build_doctor_report()
    if as_json:
        click.echo(json.dumps(report, indent=2))
        raise click.exceptions.Exit(0 if report["status"] != "fail" else 1)

    marks = {"ok": "[green]✓[/]", "warn": "[yellow]![/]", "fail": "[red]✗[/]"}
    for finding in report["findings"]:
        console.print(
            f"{marks[finding['status']]} [bold]{finding['name']:14}[/] {finding['detail']}",
            highlight=False,
        )
        if finding["remedy"]:
            console.print(f"    [cyan]→ {finding['remedy']}[/]", highlight=False)

    summary = {
        "ok": "[green]Everything is ready.[/]",
        "warn": "[yellow]Usable, with the warnings above.[/]",
        "fail": "[red]Fix the failures above before building.[/]",
    }
    console.print(f"\n{summary[report['status']]}")
    raise click.exceptions.Exit(0 if report["status"] != "fail" else 1)


@click.command()
@click.option(
    "-o",
    "--output",
    default="docs/stk-report.html",
    help="HTML output path.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def report(output, as_json):
    """Generate a static project report."""
    routes = build_routes_report(cli_app())
    verify_report = build_verify_report()
    report_data = {"routes": routes, "verification": verify_report}
    if as_json:
        click.echo(json.dumps(report_data, indent=2))
        return

    html_report = build_project_report_html(routes, verify_report)
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_report)
    console.print(f"[green]Project report written:[/] {output_path}")


def _run_stk(args):
    result = subprocess.run([sys.executable, "-m", "stk", *args], check=False)
    if result.returncode != 0:
        raise click.ClickException(f"stk {' '.join(args)} failed")


@click.command("new")
@click.argument("name")
@click.option(
    "--migrate/--no-migrate",
    default=True,
    help="Autogenerate and apply the migration for the new model.",
)
@click.option("--port", default=5000, show_default=True, help="Port used in the URL.")
def new_module(name, migrate, port):
    """Scaffold a new extension module in the app, ending at a page you can open.

    NAME is a singular lowercase snake_case identifier (e.g. blog_post); the
    page and API use its plural (/blog_posts/).
    Writes the module package and adds it to the app's extension list.
    """
    from stk.migrations import app_label
    from stk.scaffold.generator import generate_module
    from stk.scaffold.templates import plural

    app = cli_app()
    try:
        actions = generate_module(name, app)
    except (ValueError, FileExistsError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc

    console.print(f"\n[green]Scaffolded module:[/] [bold]{name}[/]")
    for action in actions:
        console.print(f"  [blue]+[/] {action}")

    if migrate:
        # The app object predates the module; a fresh process imports it.
        # Autogenerate compares against a database at its heads.
        _run_stk(["db", "upgrade"])
        _run_stk(["db", "revision", "-m", f"add {name}"])
        _run_stk(["db", "upgrade"])
        console.print(f"  [blue]+[/] migration generated and applied for {name}")

    url = f"http://localhost:{port}/{plural(name)}/"
    console.print(f"\n[green]Open:[/] [bold]{url}[/]  [dim](start it with: stk run)[/]")
    console.print(
        f"""[dim]Then:[/]
  Shape the domain in [bold]{app_label(app)}/{name}/models.py[/]{
            ', and re-run `stk db revision -m "..." && stk db upgrade`'
            if migrate
            else ', then `stk db revision -m "add ' + name + '"` and `stk db upgrade`'
        }
  Keep it honest with [bold]stk verify --watch[/] while you edit
"""
    )
