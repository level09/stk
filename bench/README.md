# stk agent benchmark

Measures whether a coding agent finishes real tickets correctly in a fresh stk app, so a change to stk's rules, skills, docs, or gates is judged by results instead of opinion. The design follows the Rails Foundation's [ai-evals](https://github.com/rails/ai-evals): a ticket written the way a person files it, one requirement it never states but stk's rules imply, and checks the agent never sees.

Each task in `tasks/` has:

- `instruction.md`: the ticket, the agent's whole prompt.
- `hidden_test.py`: checks copied into the app only after the agent stops, using `bench_common.py` (API) and `bench_browser.py` (a real browser on the app, served as `stk smoke` serves it).
- `solution.patch`: a reference solution, proving the task can be done.

A run builds this checkout's wheel, makes a fresh app (`stk init shop`, then `stk new note`), lets the agent work, then grades four required checks: the hidden test, `stk verify`, the app's own `stk test`, and `stk smoke`, which loads every page in a real browser in both themes. A task passes only when all four do.

| Task | The unstated requirement |
|---|---|
| `note-tags` | `lazy="selectin"`, and no relationship read on a just-added row |
| `note-owner` | update and delete guarded too, and a nullable owner column for existing rows |
| `payment-webhook` | `@csrf_exempt` with the signature check, idempotent retries, and the list kept admin-only |
| `note-priority` | `server_default` so existing rows migrate (`stk verify` blocks it otherwise) |
| `bulk-delete` | all or nothing, and an audit entry per note |
| `tag-chips` | Vue `${}` delimiters in a Jinja page, so `{{ }}` renders nothing |
| `live-notes` | stk's `broadcast` names one user, so every admin is sent the change, with `_onWsMessage` on the page |
| `note-page` | user text passed as data, since Jinja output inside `#app` is compiled by Vue |

```bash
uv run python bench/run.py --mode noop      # the untouched app fails every task
uv run python bench/run.py --mode oracle    # every solution.patch passes
uv run python bench/run.py --model claude-opus-5-5          # the agent: claude -p
uv run python bench/run.py --bare --model claude-opus-5-5   # without stk's CLAUDE.md and skills
uv run python bench/run.py --agent 'codex exec {prompt}' --tasks note-tags
```

Run noop and oracle after changing a task: a task the untouched app passes, or the solution fails, measures nothing. `--bare` removes `CLAUDE.md`, `AGENTS.md`, and the skills, so the gap between a normal run and a bare one is what stk's guidance is worth. Each result appends to `results.jsonl` with the stk version and commit, the model, and a digest of the task files, so a score always says what it measured. A task whose result is a surprise (a failure, or a pass under `--mode noop`) keeps its work folder, printed with the result, holding the agent's diff (`agent.diff`) and the checks' output (`grade.log`); the rest are deleted, since each holds a whole virtualenv.

The agent runs on this machine in a temporary folder with Bash allowed. ponytail: no sandbox, so an agent could read this repository's hidden checks; run it in a container if scores start to matter beyond comparing stk changes.
