"""`stk secret`: put a secret in .env without showing it to an agent.

These commands never load the app: it refuses to start while a required secret is
missing, which is when they are needed.
"""

import io
import json
import os
import re
import sys

import click
from dotenv import dotenv_values, set_key
from rich.table import Table

from stk.cli.base import console, project_root


def _env_file():
    path = project_root() / ".env"
    if not path.is_file():
        raise click.ClickException(f"{path} is missing: copy .env-sample to .env first")
    return path


def _check_name(_ctx, _param, name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        # Never echo it: a swapped argument could be the secret itself.
        raise click.BadParameter("use letters, digits and underscores, like STRIPE_KEY")
    return name


def _read_value(name):
    if sys.stdin.isatty():
        return click.prompt(name, hide_input=True).strip()
    if value := sys.stdin.read().strip():
        return value
    raise click.ClickException(
        f"no value for {name}. The person who has it runs one of these, so it stays "
        "out of the chat:\n"
        f"  uv run stk secret set {name}              (own terminal, hidden prompt)\n"
        f"  ! pbpaste | uv run stk secret set {name}  (Claude Code on macOS, from the clipboard)"
    )


@click.group()
def secret():
    """Set secrets in .env without showing them."""


@secret.command("set")
@click.argument("name", callback=_check_name)
def secret_set(name):
    """Write NAME to .env, from a hidden prompt or stdin."""
    path = _env_file()
    value = _read_value(name)
    if not value:
        raise click.ClickException(f"empty value: {name} was not changed")
    if re.search(r"\$\{[^}]*\}", value):
        raise click.ClickException(
            "the value contains ${...}, which .env replaces with another variable. "
            f"Set {name} in the process's environment instead"
        )

    # stk loads .env into the environment, so only a different value is an override.
    overridden = os.environ.get(name) not in (None, dotenv_values(path).get(name))
    # A worktree links the main .env: write through the link, never replace it.
    set_key(path, name, value, follow_symlinks=True)
    click.echo(f"{name} is set in .env. Restart the app to load it.")
    if overridden:
        click.echo(
            f"Warning: the environment already sets {name}, and that value wins.",
            err=True,
        )


@secret.command("list")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON.")
def secret_list(as_json):
    """List the names in .env and .env-sample with their state, never a value."""
    path = _env_file()
    sample_file = path.with_name(".env-sample")
    text = sample_file.read_text() if sample_file.is_file() else ""
    sample = dotenv_values(stream=io.StringIO(text))
    # `stk verify` keeps STK_REQUIRED_IN_PRODUCTION in the sample, maybe commented out.
    commented = re.findall(r"^#\s*([A-Za-z_][A-Za-z0-9_]*)=", text, re.M)
    names = sample | dotenv_values(path)
    names |= dict.fromkeys(name for name in commented if name not in names)

    def status(name):
        value = os.environ.get(name) or names[name]
        if not value:
            return "missing" if name in sample else "commented out"
        return "sample value" if value == sample.get(name) else "set"

    rows = {name: status(name) for name in names}
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    table = Table("Name", "Status")
    for name, state in rows.items():
        table.add_row(name, state)
    console.print(table)
