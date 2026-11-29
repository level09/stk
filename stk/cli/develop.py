"""Starting an app, serving it locally, and running its durable jobs."""

import errno
import os
import socket
import subprocess
import sys
from pathlib import Path

import click

import stk
from stk.cli.base import (
    app_root,
    app_spec,
    changed_source,
    cli_app,
    console,
    project_root,
    run_async,
)


@click.command("init")
@click.argument("name")
@click.option(
    "--source",
    default=None,
    help="Install stk from this checkout or wheel instead of the stkit package.",
)
def init(name, source):
    """Start a new app package NAME in ./NAME, depending on this stk version."""
    from stk.scaffold.generator import generate_app

    try:
        actions = generate_app(name, Path.cwd() / name, source)
    except (ValueError, FileExistsError) as exc:
        raise click.ClickException(str(exc)) from exc

    for action in actions:
        console.print(f"  [blue]+[/] {action}")
    console.print(
        f"""
[green]App {name} is ready.[/] Next:
  cd {name}
  uv run stk db upgrade && uv run stk install
  uv run stk run
"""
    )


@click.command("run")
@click.option("--host", default="127.0.0.1", help="The interface to bind to.")
@click.option("-p", "--port", default=5000, help="The port to bind to.")
@click.option(
    "--reload/--no-reload",
    default=None,
    help="Restart on code changes (default: on with STK_ENV=development or QUART_DEBUG).",
)
def run(host, port, reload):
    """Run a local development server (uvicorn, as in production)."""
    import uvicorn

    _require_free_port(host, port)
    from quart.helpers import get_debug_flag

    app = cli_app()
    if reload is None:
        reload = get_debug_flag() or app.config.get("STK_ENV") == "development"
    if app.config.get("STK_ENV") == "development":
        from stk.scaffold.agent_files import sync_agent_files

        package = app.import_name.split(".")[0]
        for path in sync_agent_files(project_root(), package)[0]:
            console.print(f"  [blue]~[/] {path} updated to stk {stk.__version__}")
    # Hypercorn, Quart's own runner, waits forever on open tabs at Ctrl+C. The
    # timeout ends long-lived streams (/ws, SSE); browsers reconnect.
    uvicorn.run(
        app_spec(),
        host=host,
        port=port,
        reload=reload,
        reload_dirs=[app.root_path, str(Path(stk.__file__).parent)],
        app_dir=str(app_root()),
        timeout_graceful_shutdown=3,
    )


def _require_free_port(host, port):
    # uvicorn logs EADDRINUSE and exits, easy to miss when backgrounded while
    # the old server keeps serving stale code.
    with socket.socket() as probe:
        # Bind as uvicorn does, so a TIME_WAIT leftover is not a false alarm.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
        else:
            return
    try:
        pids = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            capture_output=True,
            text=True,
        ).stdout.split()
    except FileNotFoundError:  # no lsof (slim containers): report without a pid
        pids = []
    holder = f" by pid {', '.join(pids)}" if pids else ""
    raise click.ClickException(
        f"port {port} is in use{holder}. Stop it or pass --port."
    )


@click.command("worker")
@click.option(
    "--timeout",
    default=3600,
    help="Seconds a job may run before it is cancelled and retried.",
)
def worker(timeout):
    """Run queued durable jobs until stopped (SIGTERM or Ctrl-C)."""
    from stk.tasks import work

    app = cli_app()
    until = None
    if app.config.get("STK_ENV") == "development":
        roots = (app.root_path, os.path.dirname(stk.__file__))

        def until():
            return changed_source(*roots)

    async def run():
        # Jobs use current_app (mail, file store, config) like a request does.
        async with app.app_context():
            await work(timeout, until)

    console.print("[green]Worker started[/]")
    run_async(run())
    if until and (path := until()):
        # Between jobs, so none is cut short; development only, as `stk run`
        # reloads there. Elsewhere a deploy restarts the worker.
        console.print(f"[yellow]{path} changed: restarting the worker[/]")
        os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])
    console.print("Worker stopped")
