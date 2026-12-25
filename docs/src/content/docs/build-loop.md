---
title: "The Build Loop"
description: "Scaffold, edit, and know instantly whether you broke something"
sidebar:
  label: "Build Loop"
---

Every stk command lives under `stk`. Run `stk --help` to see them grouped by purpose.

```bash
uv run stk --help
```

Prefer bare `stk`? Activate the venv once per shell:

```bash
source .venv/bin/activate
stk run
```

## 1. Is everything ready?

```bash
uv run stk doctor
```

```
✓ env file       .env
✓ app            myapp.app:app
✓ secrets        SECRET_KEY and password salt look random
✓ database       sqlite stk.db (124 KiB)
! migrations     database is behind: stk_0002 not applied
    → uv run stk db upgrade
✓ admin user     1 admin(s)
✓ assets         vue 3.5.40 vuetify 4.1.6
✓ agent login    disabled
✓ overrides      no copies of stk files
✓ browser        chromium ready for stk smoke
✓ shell          ptpython: highlighting and completion

Usable, with the warnings above.
```

`overrides` warns about each app template or static file that replaces one of stk's whole (a copy that no longer receives stk's fixes). Templates that extend `stk/<name>`, `_brand.html`, `_head.html`, `_auth_panel.html`, `index.html`, `dashboard.html`, `static/css/app.css`, and images are meant to be replaced and pass.

Every line that is not `✓` tells you the command that fixes it. A `!` is a warning, a
`✗` is a failure, and the exit code is `1` only on a failure, so it works in scripts.
`--json` for tooling.

## 2. Scaffold a feature

```bash
uv run stk new invoice
```

`NAME` is a lowercase snake_case identifier. This writes an extension package into your
app (`myapp/invoice/`: model, views, template, and an `init_app` that registers the
blueprint and its sidebar entry), adds it to `extensions` in `myapp/app.py`, generates
the migration for the new model in the app's lineage, applies it, and then tells you
where to look. It never touches stk's files:

```
Open: http://localhost:5000/invoices/  (start it with: stk run)
```

Pass `--no-migrate` if you would rather write the migration yourself, and `--port` if
your dev server is not on 5000.

To reshape the new model, edit it and add a second revision with
`uv run stk db revision -m "..."`. To replace the scaffold's revision instead, run
`uv run stk db downgrade -1` before you delete its file: a deleted file that is still
applied leaves the database stamped at a revision nothing defines.

## 3. Keep the gate running while you edit

```bash
uv run stk verify --watch
```

It checks everything once, then polls for saved files and re-runs only what the change
can break. A `.py` edit re-runs ruff, the sanity checks, and migration drift; a template,
JS, or CSS edit re-runs only the sanity checks.

```
changed: myapp/invoice/models.py
✗ migration-drift
    add_column: invoice due_date
    → uv run stk db revision -m "describe change" && uv run stk db upgrade
✓ ruff
✓ checks
```

Leave it in a split pane. You find out the moment you break something, not ten
minutes later, and the fix is on screen.

## 4. Prove it in a real browser

```bash
uv run stk smoke /invoices/ /invoices/1   # while you work: only these pages, signed in as an admin
uv run stk smoke                          # before you finish: every page
```

Name pages for a quick look, or to reach one with an argument in its path. Run it without
paths before you finish: a change can break a page you did not name.

Smoke boots a throwaway app on a free port against a temporary database. Without paths, it
drives Chromium through the home page, login, dashboard, and admin users page, then visits every other
GET page that takes no URL arguments. It fails on any of: an HTTP status of 400 or
above, a page that never rendered (Vue did not mount, so `v-cloak` still hides it, or
nothing visible was drawn), a console or uncaught error, a failed request, or button,
chip, and alert text below 3:1 contrast with its background. A page smoke could not
measure fails too: an unmeasured page proves nothing. A 401 with a
`WWW-Authenticate: Bearer` challenge passes: a token API rightly refuses a browser
that holds no token. That contrast check catches the class of bug no
console error ever reports. Each page leaves a full-page screenshot in `.stk/smoke/`,
named after it (`dashboard.png`, `/monitor/runs` as `monitor-runs.png`), and each run
clears the last run's. The signed-in pages then run again in the dark theme, with the
same checks except copy, as `dashboard dark` with `dashboard-dark.png`, because a
colour that only breaks in one theme passes in the other. `--json` emits the per-page report, with each page's
`screenshot` path and its `aria` snapshot: the accessibility tree as YAML
(`- heading "Invoices"`, `- button "Add"`, table rows), which reads a page's structure
as text without opening the screenshot. Dark-theme pages leave it empty.

Smoke also fails on a page that works but reads badly. It reads the visible text of
each page (not scripts, styles, hidden elements, input values, or `code` and `pre`
blocks) and flags:

| Rule | Catches |
|---|---|
| `uuid` | A uuid where a name belongs |
| `hex-id` | A raw id or hash fragment, such as `Request 1fbaac41`; a run labelled `SHA-256:` or `hash` passes, and so does a mixed-case name such as `Ed25519` |
| `snake-case` | A storage token such as `pending_review` instead of words |
| `raw-score` | A decimal after score, similarity, confidence, distance, or cosine |
| `one-plural` | A count of 1 with a plural noun, such as `1 items` |
| `broken-value` | `undefined`, `null`, `NaN`, or `[object Object]` printed as a value |
| `repeated-row` | The same row three or more times in one list |

Each finding prints as `reads badly: <rule> '<text>'` under its page, and `--json`
lists them in the page's `copy` array as `{rule, text}`. When the text is deliberate,
add a regex for it to `STK_SMOKE_COPY_ALLOW` on your app's `Config`; a finding whose
text matches any entry passes:

```python
class Config(stk.Config):
    STK_SMOKE_COPY_ALLOW = (r"Ed25519",)
```

### Real rows: seed.py

An empty database renders every list as its empty state, so a template that breaks
only on a row (a missing method in a `v-for`, a field that is sometimes null) passes.
Give the app one `seed.py` next to `app.py`:

```python
async def run(session):
    from myapp.invoice.models import Invoice

    session.add_all(Invoice(name=f"Sample invoice {n}") for n in range(1, 4))
```

`stk smoke` runs it on its temporary database after migrations, locally and in CI, so
every page renders with the same rows each time. `uv run stk db seed` adds the same rows
to your dev database. It runs inside the app context and commits after `run`; it does
not clear tables, so run it on a fresh database. `stk new` writes `seed.py` with three
rows of its model when the app has none, and leaves an existing one to you. Seed every
state a page branches on (an item waiting for review, an assigned one), since smoke only
sees what the seed creates. Without `seed.py`, smoke says it ran on an empty database
and `--json` reports `"seeded": false`.

Smoke needs Playwright's Chromium. `stk doctor` tells you if it is missing.

## 5. Ship

```bash
uv run stk verify && uv run stk smoke
uv run stk report          # docs/stk-report.html: routes, auth, gate results
```

`stk verify` runs ruff, the sanity checks in `stk/checks.py` against your app, and migration drift, and exits `1` if any fail. A check that could not run, such as ruff when it is not installed, leaves the run `incomplete` and also exits `1`: a check that never ran proves nothing. The sanity checks include the frontend rules that fail silently: MD2 type classes, MDI icons, Composition API `setup()`, and a `<script>` inside `{% block content %}`, each named with its file and line.
Each failure prints its reason and a remedy. In `stk verify --json`, the `checks` entry
also carries `results`: one `{name, status, detail}` per sanity check, so a tool or agent
reads which check failed and why without parsing text.
CI runs both `stk verify --json` and `stk smoke --json` (after the unit tests), so the
pair above is the same gate locally. `stk report --json` prints the routes and verify
results instead of writing HTML, and `-o` picks another output path.

## Which checks a change needs

`stk verify` and `stk smoke` are the gate for everything. Some changes need one more look:

| You changed | Also run |
|---|---|
| Templates, JS, or CSS | `uv run stk smoke`, then look at the screenshot with real rows |
| Models | `uv run stk db check` and `uv run stk db current` |
| Routes or auth | `uv run stk inspect routes --json`, then `uv run stk report` |
| Anything with logic | `uv run stk test` |

A 200 response and green tests do not prove that columns, labels, or buttons render. Look at the page.

Test configs subclass `TestingConfig` from `stk/settings.py`, not `Config`: `.env` loads at import, and `TestingConfig` pins the database, `STK_ENV`, sessions, mail, OAuth, passkeys, rate limits, and agent login so a developer's settings never reach a test. Pin anything else your test depends on.

`uv run stk test` runs every `test_*.py` module under `tests/`, subfolders included, in its own process, as many at once as the machine has cores (`-j N` to choose, module names to run only those). Modules must not share state, which holds when each test gets its own database from `stk.testing` (see [Models](/models/)). It prints each module's result as it finishes, the output of each failure, and exits 1 if any failed. Never name a test method `run`: on `IsolatedAsyncioTestCase` it replaces `TestCase.run` and the class silently runs nothing. Run a new test once by its full name and see it reported.

To stop a dev server, stop the process on its port (`lsof -tiTCP:5000 -sTCP:LISTEN | xargs kill`), not a process name pattern that can match another checkout's server.

## Signing in as a test user

Agents and scripts that drive a browser can skip the login form with a short-lived token:

```bash
STK_ENV=development STK_ENABLE_AGENT_LOGIN=1 uv run stk browser-token create --user admin@example.com --ttl 60 --next /dashboard/
```

Open the printed `/_test/login?token=...` path: it creates a normal session and redirects to `--next`. The route exists only when all of these hold, and startup fails if it is enabled anywhere else:

1. `STK_ENABLE_AGENT_LOGIN=1`
2. `STK_ENV=development`, or the app is in testing mode
3. the token is signed and younger than `STK_AGENT_LOGIN_MAX_TTL_SECONDS`
4. the user's email ends in `@example.com`

`stk smoke` uses the same route with a throwaway `smoke@example.com` admin.

## The whole loop

```bash
uv run stk doctor              # am I ready?
uv run stk new invoice         # scaffold to a clickable URL
uv run stk verify --watch      # instant feedback while editing
uv run stk smoke               # real browser before shipping
```

## Build a repair log

Start with `myapp` from [Quick Start](/getting-started/). The building manager needs a shared repair log. Every admin can search it. Only the admin who logs a repair should get a receipt.

### Search by description

Run `uv run stk new repair` in the project directory, then start or restart the server with `uv run stk run`. Sign in as an admin and open **Repairs** at `/repairs/`.

Select **Add Repair**. Enter `Lift door` as the name and `Sticks on floor 3` as the description. Save it, then add a second repair named `Hall light`.

Search for `lift`. Only **Lift door** should remain. Search for `floor` and the table should be empty. The generated list searches names only.

Open the repair extension's `views.py`. In `api_repairs_list`, replace the entire `if search:` block with this one.

```python
    if search:
        pattern = f"%{search}%"
        match = Repair.name.ilike(pattern) | Repair.description.ilike(pattern)
        query = query.where(match)
        count_query = count_query.where(match)
```

Search for `floor` again. You should see **Lift door** and a total of one. Applying the same filter to both queries keeps the pagination count correct.

### Send a private receipt

New apps include [notifications](/background-work/#notifications). Add `from stk.notification import notify` above the import of `Activity` in the same file. In `api_repair_create`, insert this call after `Activity.register` and before `await g.db_session.commit()`.

```python
        await notify(
            current_user.id,
            "Repair logged",
            body=item.name,
            link="/repairs/",
            session=g.db_session,
        )
```

Create another repair. Open the bell and select **Repair logged** to return to the list. The request session keeps the repair and its receipt in one transaction. If the save rolls back, nobody gets a receipt.

### Test both admins

Save this as `test_repairs.py` in the app's `tests` directory. The test signs in two admins on a temporary database. Both can find the repair, but only the creator gets a receipt.

```python
import unittest

import stk.extensions as ext
from stk.testing import migrated_app, signed_in_client
from stk.user.models import Role, User

from myapp.app import extensions
from myapp.settings import Config


class RepairTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = self.enterContext(migrated_app("myapp.app", Config, extensions))

    async def test_shared_search_and_private_receipt(self):
        async with ext.async_session_factory() as db:
            admin = Role(name="admin")
            for email in ("lee@example.com", "sam@example.com"):
                db.add(User(email=email, active=True, password="unused", roles=[admin]))
            await db.commit()

        lee = await signed_in_client(self.app, "lee@example.com")
        sam = await signed_in_client(self.app, "sam@example.com")
        repair = {"name": "Lift door", "description": "Sticks on floor 3"}
        response = await lee.post("/api/repair/", json={"item": repair})
        self.assertEqual(response.status_code, 200)

        for client in (lee, sam):
            page = await (await client.get("/api/repairs?search=floor")).get_json()
            self.assertEqual(page["total"], 1)
            self.assertEqual(page["items"][0]["name"], "Lift door")

        inbox = await (await lee.get("/api/notifications")).get_json()
        self.assertEqual(inbox["items"][0]["body"], "Lift door")
        other = await (await sam.get("/api/notifications")).get_json()
        self.assertEqual(other["total"], 0)
```

Run `uv run stk test tests.test_repairs` and expect one passing test. Then run `uv run stk verify` and `uv run stk smoke` to check the app and render the page in Chromium.
