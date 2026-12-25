# CLAUDE.md

Guidance for coding agents working on __App__. `AGENTS.md` is a symlink to this file.

<!-- BEGIN:stk-agent-rules -->
stk owns this block: `uv run stk run` rewrites it in development when stk is upgraded. Put project rules after it.

__App__ is built on stk, installed as the `stkit` package and imported as `stk`.
`__app__/app.py` composes it: `Stk(__name__, config=Config, extensions=[...])`, where each
extension is a package in `__app__/` with `init_app(app)`. Never edit stk's files: they
are replaced on every upgrade. Override a template or static file by putting one at the
same path in `__app__/templates/` or `__app__/static/`; `stk/<name>` is the original.
stk's source is at `uv run python -c "import stk; print(stk.__path__[0])"`, inside `.venv`,
which `rg` skips as gitignored: search it with `rg -uu <pattern> <that path>`.

## Where truth lives

1. **The running app.** Ask it before reading files: `uv run stk inspect context --json` (routes with auth, models), `uv run stk inspect commands --json` (every command and option), `uv run stk doctor` (app state, each problem with its fix). `uv run stk new <module>` writes the canonical CRUD extension; copy its patterns.
2. **stk's docs**, matching the installed version: `uv run stk docs` lists the pages and `uv run stk docs <page>` prints one. Read the page for your task before writing code; for a JSON API, `uv run stk docs json-api` replaces reading stk's source.
3. **Skills** in `.claude/skills/` (mirrored at `.agents/skills/`): `stk-blueprint`, `stk-api`, `stk-migrate`, `stk-deploy`, `stk-verify`, and `stk-lessons` (when a gotcha the docs missed costs you time, log one line in `.stk/lessons.md`).

## Commands

```bash
uv run stk run                      # Dev server at localhost:5000 (--port 5001 on macOS)
uv run stk db upgrade               # stk's migrations, then the app's
uv run stk install                  # Create admin
uv run stk doctor                   # What is wrong, and its fix
uv run stk new <module>             # Extension + migration
uv run stk verify --watch           # Re-check on every save
uv run stk smoke /notes/            # Browser check, one page
uv run stk smoke --json             # All pages, at the end
uv run stk shell -c "await count(User)"   # One-shot query
uv run stk db revision -m "desc"    # Autogenerate in the app's lineage, then: uv run stk db upgrade
uv run ruff check --fix . && uv run ruff format .
uv run stk test                     # One process per test module
```

## Rules that fail silently

Backend:
- Async SQLAlchemy, no `db` object. Models inherit `Base` from `stk/extensions.py`. Requests use `g.db_session`; CLI code and tasks use `ext.async_session_factory()`.
- A second session inside a request (`consume_limit()`, `enqueue()`, `notify()`) goes before its first query or after its commit, or parallel load drains the pool.
- Every handler is `async def`; await every DB call. Import from `quart` and `quart_security`, never `flask*`.
- Every relationship uses `lazy="selectin"`. Never read a relationship on a row you just `add()`ed: load it with `await session.get(...)` or a query, or you get `MissingGreenlet`.
- `User.from_dict()`, `Activity.register()`, `Session.create_session()` and the auth signal handlers are async.
- Pagination is manual: `offset().limit()` plus `select(func.count())`.
- stk's own frontend sends mutations as `{item: {...}}`.
- `Activity.register()` stores audit events and does not broadcast. `broadcast()` needs an explicit recipient; `session=` sends it at commit.
- SQLite migrations: DDL is not transactional; a new NOT NULL column needs `server_default` in migration and model; keep the constraint naming convention on `Base.metadata`.
- `stk verify` blocks drops, renames, retypes, and NOT NULL adds without a default in `upgrade()`. A rename is usually a mistaken drop + add from autogenerate; mark a deliberate one with `# destructive: <reason>`.
- Database tests use `migrated_app` and `signed_in_client` (`stk.testing`); other test configs subclass `TestingConfig`, never `Config`, because `.env` loads at import.
- Apps attach tables to core ones by foreign key (`user.id`); core models are fixed. App revisions depend on stk's head, so never merge heads by hand.
- An app overrides a template or static file by putting one at the same path; `stk/<name>` is the original. Override a block, do not copy the layout. Python is never overridden.

Frontend:
- A page is a Vue component (Options API only) in `static/<module>/index.js` with normal `{{ }}`. Its Jinja template holds only `<page-view>` and `mountPage(page, props)`; pass server data as props. Copy what `stk new` writes.
- No backticks or `${}` in its template string: `:href="'/notes/' + note.id"`.
- Markup in `{% block content %}` uses `${}`, and Vue runs user text printed there: read the docs first.
- Template expressions cannot see page globals: `app.config.globalProperties.name = value` before mount. The production build fails silently, so look at the rendered page.
- Vuetify 4 uses MD3 type classes (`text-title-large`, not `text-h6`); MD2 classes do nothing. Icons are Tabler (`ti ti-*`), never MDI.

Security:
- stk owns authentication in-process: no third-party auth service unless that is the task. JSON sign-in: copy the routes in `stk docs json-api`, never write your own checks. Never replace stk's request hooks.
- All mutations require CSRF. Only a sessionless webhook opts out, with `@csrf_exempt` under the route decorator, and it must authenticate the caller itself (e.g. HMAC).
- Public password registration stays off by default. OAuth never auto-links emails and still enforces local MFA.
- Agent browser login (`STK_ENABLE_AGENT_LOGIN`) is development/testing only; startup fails elsewhere.
- Never commit secrets, databases, reviews, or machine paths: `stk verify` fails on them. Never ask for a secret in chat: the user runs `uv run stk secret set NAME`.

Product:
- Rename an app with `APP_NAME` / `APP_TAGLINE` / `APP_DESCRIPTION` and its own `templates/_brand.html` and favicon. Never edit names across templates.
- Before reporting UI work done, run `uv run stk smoke` and look at a screenshot with real rows. A 200 and green tests do not prove a page renders.
<!-- END:stk-agent-rules -->

## First build

stk starts plain: the app's name as the logo, a letter as the icon, system type, no artwork. On the first
build, design the product from its idea: name, copy, colours, typeface, logo, home page and the panel beside
the sign-in form. `uv run stk docs branding` lists the files. Draw the logo yourself as SVG: one shape from
what the product does, no stock symbol, clear at 16 pixels. Then look at the home, sign-in and main page in
light and dark, with realistic rows.
