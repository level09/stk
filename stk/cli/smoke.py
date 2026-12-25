"""Real-browser smoke check: boot a throwaway app, drive it with Playwright."""

import asyncio
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import click
import httpx2

from stk.agent_login import create_agent_login_token
from stk.cli.base import cli_app, run_async
from stk.cli.copy_rules import ROWS_JS, VISIBLE_TEXT_JS, copy_findings

SMOKE_EMAIL = "smoke@example.com"
SMOKE_PASSWORD = "SmokePassword123!"
SMOKE_DIR = Path(".stk/smoke")
SMOKE_SCREENSHOT = SMOKE_DIR / "dashboard.png"


def screenshot_path(name):
    """One full-page screenshot per page: /monitor/runs -> .stk/smoke/monitor-runs.png."""
    return (
        SMOKE_DIR
        / f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'home'}.png"
    )


# Text the same colour as what it sits on renders invisible without raising a
# console error, so the browser has to measure it. 3:1 is the WCAG floor for
# large/bold text; below ~1.5 the element is effectively gone.
MIN_CONTRAST_RATIO = 3.0
_CONTRAST_TEMPLATE = """() => {
  const parse = (value) => {
    const parts = value.match(/[\\d.]+/g);
    if (!parts) return null;
    const nums = parts.map(Number);
    const scale = value.startsWith('color(') ? 255 : 1;
    return {r: nums[0] * scale, g: nums[1] * scale, b: nums[2] * scale,
            a: nums.length > 3 ? nums[3] : 1};
  };
  const luminance = ({r, g, b}) => {
    const channel = (v) => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  };
  const flatten = (fg, bg) => ({
    r: fg.r * fg.a + bg.r * (1 - fg.a),
    g: fg.g * fg.a + bg.g * (1 - fg.a),
    b: fg.b * fg.a + bg.b * (1 - fg.a),
    a: 1,
  });
  const backdrop = (element) => {
    for (let node = element; node; node = node.parentElement) {
      const background = parse(getComputedStyle(node).backgroundColor);
      if (background && background.a > 0.5) return background;
    }
    // Nothing painted: the browser canvas, white unless the page says otherwise.
    return {r: 255, g: 255, b: 255, a: 1, unpainted: true};
  };
  const findings = [];
  for (const element of document.querySelectorAll('.v-btn, .v-chip, .v-alert')) {
    if (!element.offsetParent || !element.innerText.trim()) continue;
    const foreground = parse(getComputedStyle(element).color);
    if (!foreground) continue;
    const background = backdrop(element);
    const text = flatten(foreground, background);
    const [a, b] = [luminance(text), luminance(background)];
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < __MIN_RATIO__) {
      findings.push({label: element.innerText.trim().slice(0, 32),
                     ratio: Math.round(ratio * 100) / 100,
                     unpainted: !!background.unpainted});
    }
  }
  return findings;
}"""
CONTRAST_JS = _CONTRAST_TEMPLATE.replace("__MIN_RATIO__", str(MIN_CONTRAST_RATIO))


# A 200 with no console error can still be a blank page: Vue never mounted
# (v-cloak still hides #app) or nothing visible was drawn.
RENDER_JS = """() => ({
  cloaked: document.querySelectorAll('[v-cloak]').length,
  chars: document.body ? document.body.innerText.trim().length : 0,
})"""


def _render_problems(render):
    if render is None:
        return ["smoke could not tell whether the page rendered"]
    if render["cloaked"]:
        return ["page never rendered: Vue did not mount, v-cloak still hides it"]
    if not render["chars"]:
        return ["page is blank: no visible text"]
    return []


FIXED_SMOKE_PATHS = ("/", "/login", "/dashboard/", "/users/")
# Prefixes that are not pages, or whose GET starts an auth flow or redirect
# (OAuth logins, agent login).
_SKIP_PREFIXES = ("/api/", "/static", "/_test", "/login", "/logout")


def machine_paths(app):
    """Paths a browser never opens as a page: WebSockets and @csrf_exempt webhooks."""
    return {
        rule.rule
        for rule in app.url_map.iter_rules()
        if rule.websocket
        or getattr(app.view_functions.get(rule.endpoint), "_stk_csrf_exempt", False)
    }


def discover_smoke_paths(routes, skip=frozenset()):
    """Pick parameterless GET pages from build_routes_report that smoke should visit."""
    return sorted(
        route["rule"]
        for route in routes
        if "GET" in route["methods"]
        and not route["arguments"]
        and "<" not in route["rule"]
        and route["blueprint"] != "security"
        and not route["rule"].startswith(_SKIP_PREFIXES)
        and route["rule"] not in FIXED_SMOKE_PATHS
        and route["rule"] not in skip
    )


def _contrast_cause(finding):
    if finding.get("unpainted"):
        return (
            "sits on no page background: nothing behind it is painted, so the "
            "browser canvas shows through; give body a background"
        )
    return f"contrast {finding['ratio']}:1"


def build_smoke_report(pages, dashboard_screenshot, copy_allow=()):
    """Return a browser smoke report with per-page failure reasons."""
    page_reports = []
    for page in pages:
        problems = []
        status_code = page.get("status")
        # A token API refusing a browser that holds no token is the right answer;
        # the browser logs the 401 as a console error.
        token_api = status_code == 401 and page.get("challenge", "").lower().startswith(
            "bearer"
        )
        if token_api:
            pass
        elif status_code is None:
            problems.append("no document response")
        elif status_code >= 400:
            problems.append(f"HTTP {status_code}")
        else:
            problems.extend(_render_problems(page.get("render")))

        for entry in [] if token_api else page.get("console", []):
            if entry["type"] == "error":
                problems.append(f"console error: {entry['text']}")
            elif entry["type"] == "pageerror":
                problems.append(f"uncaught error: {entry['text']}")

        for request in page.get("failed_requests", []):
            failure = request.get("failure") or "unknown"
            problems.append(f"request failed: {request['url']} {failure}")

        for finding in page.get("low_contrast", []):
            problems.append(
                f'invisible text: "{finding["label"]}" {_contrast_cause(finding)}'
            )

        copy = copy_findings(page.get("text", ""), page.get("rows", ()), copy_allow)
        for finding in copy:
            problems.append(f'reads badly ({finding["rule"]}): "{finding["text"]}"')

        page_reports.append(
            {
                "name": page["name"],
                "path": page["path"],
                "status_code": status_code,
                "status": "failed" if problems else "passed",
                "screenshot": page.get("screenshot"),
                "console": page.get("console", []),
                "failed_requests": page.get("failed_requests", []),
                "low_contrast": page.get("low_contrast", []),
                "copy": copy,
                "aria": page.get("aria", ""),
                "problems": problems,
            }
        )

    status = (
        "passed"
        if all(page["status"] == "passed" for page in page_reports)
        else "failed"
    )
    return {
        "status": status,
        "dashboard_screenshot": str(dashboard_screenshot),
        "pages": page_reports,
    }


def smoke_exit_code(report):
    return 0 if report["status"] == "passed" else 1


def _free_localhost_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _smoke_env(database_uri):
    env = os.environ.copy()
    env.update(
        {
            "SECRET_KEY": secrets.token_urlsafe(32),
            "SECURITY_PASSWORD_SALT": secrets.token_urlsafe(32),
            "SQLALCHEMY_DATABASE_URI": database_uri,
            "STK_ENV": "development",
            "STK_ENABLE_AGENT_LOGIN": "true",
            "SESSION_COOKIE_SECURE": "False",
        }
    )
    # Empty, not removed: each child reloads .env, which fills in missing keys.
    env.update({"REDIS_URL": "", "REDIS_SESSION": ""})
    return env


def _run_smoke_setup(env, seed):
    commands = [
        [sys.executable, "-m", "stk", "db", "upgrade"],
        [
            sys.executable,
            "-m",
            "stk",
            "install",
            "--email",
            SMOKE_EMAIL,
            "--password",
            SMOKE_PASSWORD,
        ],
    ]
    if seed:
        commands.append([sys.executable, "-m", "stk", "db", "seed"])
    for command_args in commands:
        result = subprocess.run(
            command_args,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        if result.returncode != 0:
            raise click.ClickException(
                "smoke setup failed for "
                f"{' '.join(command_args)}\n{result.stdout.strip()}\n{result.stderr.strip()}"
            )


def _prepare_smoke(app, secret_key):
    """Return an agent login token and the extra page paths to visit."""
    from stk.cli.reports import build_routes_report

    async def _create_token():
        async with app.app_context():
            # Signed with the key the smoke server runs with, not the app's own.
            app.config["SECRET_KEY"] = secret_key
            token = create_agent_login_token(SMOKE_EMAIL, "/dashboard/")
        skip = machine_paths(app) | set(app.config.get("STK_SMOKE_SKIP", ()))
        paths = discover_smoke_paths(build_routes_report(app), skip)
        return token, paths

    return run_async(_create_token())


def _start_smoke_server(port, env):
    # A pipe nobody reads fills at 64 KB of access log and freezes the server.
    log = tempfile.TemporaryFile("w+")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "stk",
            "run",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-reload",
        ],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    process.log = log
    return process


def _wait_for_smoke_server(base_url, process):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            process.log.seek(0)
            raise click.ClickException(
                "smoke server exited before accepting requests\n"
                + process.log.read().strip()
            )
        try:
            response = httpx2.get(f"{base_url}/login", timeout=1)
            if response.status_code < 500:
                return
        except httpx2.HTTPError:
            pass
        time.sleep(0.2)
    raise click.ClickException("smoke server did not start within 20 seconds")


def _stop_smoke_server(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    process.log.close()


async def _visit_smoke_page(context, base_url, name, path):
    page = await context.new_page()
    console_entries = []
    failed_requests = []

    def _record_console(message):
        if message.type in {"error", "warning"}:
            console_entries.append({"type": message.type, "text": message.text})

    def _record_failed_request(request):
        failure = request.failure
        if callable(failure):
            failure = failure()
        failed_requests.append({"url": request.url, "failure": failure or ""})

    def _record_page_error(error):
        console_entries.append({"type": "pageerror", "text": str(error)})

    page.on("console", _record_console)
    page.on("pageerror", _record_page_error)
    page.on("requestfailed", _record_failed_request)
    response = await page.goto(f"{base_url}{path}", wait_until="networkidle")
    from playwright.async_api import Error as PlaywrightError

    try:
        render = await page.evaluate(RENDER_JS)
        low_contrast = await page.evaluate(CONTRAST_JS)
        text = await page.evaluate(VISIBLE_TEXT_JS)
        rows = await page.evaluate(ROWS_JS)
        # The page's accessibility tree as YAML: headings, buttons, and rows an
        # agent can read as text instead of opening the screenshot.
        aria = await page.locator("body").aria_snapshot()
    except PlaywrightError as exc:
        # One page smoke cannot read fails that page, not the whole run.
        console_entries.append(
            {"type": "pageerror", "text": f"smoke could not read the page: {exc}"}
        )
        render, low_contrast, text, rows, aria = None, [], "", [], ""
    shot = screenshot_path(name)
    # The folder starts empty each run, so a taken name is another page this run.
    for n in range(2, 100):
        if not shot.exists():
            break
        shot = screenshot_path(f"{name}-{n}")
    try:
        await page.screenshot(path=str(shot), full_page=True)
    except PlaywrightError as exc:
        console_entries.append(
            {"type": "pageerror", "text": f"smoke could not screenshot the page: {exc}"}
        )
        shot = None
    await page.close()
    return {
        "name": name,
        "path": path,
        "status": response.status if response else None,
        "challenge": response.headers.get("www-authenticate", "") if response else "",
        "render": render,
        "console": console_entries,
        "failed_requests": failed_requests,
        "low_contrast": low_contrast,
        "text": text,
        "rows": rows,
        "aria": aria,
        "screenshot": shot and str(shot),
    }


async def _run_playwright_smoke(base_url, token, extra_paths, copy_allow, only=()):
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise click.ClickException(
            "Playwright is not installed. Run `uv sync --extra dev`."
        ) from exc

    # Last run's pages would pass for this run's.
    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    for old in SMOKE_DIR.glob("*.png"):
        old.unlink()
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            context = await browser.new_context()
            sign_in = ("agent-login", f"/_test/login?token={token}")
            if only:
                signed_in = [(path, path) for path in only]
                visits = [sign_in, *signed_in]
            else:
                signed_in = [
                    ("dashboard", "/dashboard/"),
                    ("admin-users", "/users/"),
                    *((path, path) for path in extra_paths),
                ]
                visits = [("home", "/"), ("login", "/login"), sign_in, *signed_in]
            pages = [
                await _visit_smoke_page(context, base_url, name, path)
                for name, path in visits
            ]
            # Again in the dark theme the switcher stores: text and surfaces that
            # only one theme breaks. Copy and structure are the same in both, so
            # they are read once.
            await context.add_init_script("localStorage.setItem('stk-theme', 'dark')")
            for name, path in signed_in:
                dark = await _visit_smoke_page(context, base_url, f"{name} dark", path)
                pages.append(dark | {"text": "", "rows": [], "aria": ""})
            await context.close()
            await browser.close()
    except PlaywrightError as exc:
        message = str(exc)
        if "Executable doesn't exist" in message or "playwright install" in message:
            raise click.ClickException(
                "Chromium is not installed. Run `uv run playwright install chromium`."
            ) from exc
        raise

    for page in pages:
        if page["name"] == "agent-login":
            page["path"] = "/_test/login?token=<redacted>"
    report = build_smoke_report(pages, SMOKE_SCREENSHOT, copy_allow)
    if only:
        report["dashboard_screenshot"] = None
    return report | {"scope": "partial" if only else "full"}


def run_smoke(only=()):
    """Boot a throwaway app on a free port and drive it with a real browser.

    `only` limits it to those paths; otherwise every page is visited.
    """
    from stk.cli.database import seed_module
    from stk.migrations import throwaway_database_url

    app = cli_app()
    seed = seed_module(app)
    with throwaway_database_url(app.config["SQLALCHEMY_DATABASE_URI"]) as database_uri:
        env = _smoke_env(database_uri)
        _run_smoke_setup(env, seed)

        token, extra_paths = _prepare_smoke(app, env["SECRET_KEY"])
        copy_allow = app.config.get("STK_SMOKE_COPY_ALLOW", ())
        port = _free_localhost_port()
        base_url = f"http://127.0.0.1:{port}"
        server = _start_smoke_server(port, env)
        try:
            _wait_for_smoke_server(base_url, server)
            return asyncio.run(
                _run_playwright_smoke(base_url, token, extra_paths, copy_allow, only)
            ) | {"seeded": seed is not None}
        finally:
            _stop_smoke_server(server)


def print_smoke_report(report):
    click.echo(f"Smoke status: {report['status']}")
    if not report.get("seeded"):
        click.echo("Pages ran on an empty database: add seed.py for real rows")
    if report.get("scope") == "partial":
        click.echo("Only the pages you named: run `stk smoke` alone before you finish")
    else:
        click.echo(f"Dashboard screenshot: {report['dashboard_screenshot']}")
    for page in report["pages"]:
        click.echo(f"{page['status'].upper()} {page['name']} {page['path']}")
        click.echo(f"  HTTP: {page['status_code']}  screenshot: {page['screenshot']}")
        for entry in page["console"]:
            click.echo(f"  console {entry['type']}: {entry['text']}")
        for finding in page.get("low_contrast", []):
            click.echo(
                f"  invisible text: {finding['label']!r} {_contrast_cause(finding)}"
            )
        for finding in page.get("copy", []):
            click.echo(f"  reads badly: {finding['rule']} {finding['text']!r}")
        for request in page["failed_requests"]:
            click.echo(
                f"  request failed: {request['url']} {request.get('failure') or ''}"
            )
        for problem in page["problems"]:
            click.echo(f"  problem: {problem}")
