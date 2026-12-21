---
title: "Background Work"
description: "Fire-and-forget tasks, durable jobs that survive a restart, in-app notifications, and pushing messages over WebSockets"
---

## Background tasks

Use `run_in_background()` for fire-and-forget async tasks. There is no Celery and no Redis requirement; the task runs on the current event loop and exceptions are logged.

```python
from stk.tasks import run_in_background


async def send_email(user_id): ...


await run_in_background(send_email(user.id))
```

For tasks that need their own DB session, `run_with_session` opens one, commits on success, and rolls back on error:

```python
from stk.tasks import run_with_session


async def cleanup_old_records(session):
    await session.execute(...)


await run_with_session(cleanup_old_records)
```

Tasks live only as long as the process. Work that must survive a restart is a durable job.

## Durable jobs

A durable job is a row in the `stk_job` table, so it survives restarts and deploys. Register an async function with `@job`; it receives a DB session and the payload as keyword arguments. Enqueue it by name from anywhere, and run `uv run stk worker` beside the web server to drain the table. Without a worker, jobs wait in the table and nothing errors; `stk doctor` warns once a queued job is five minutes past due, whether the worker is stopped or busy. The deploy script and the Compose file each run one:

```python
from stk.tasks import enqueue, job


@job
async def send_report(session, user_id):
    user = await session.get(User, user_id)
    ...


await enqueue("send_report", user_id=user.id)
```

To run a job later, `enqueue_at` takes the time first: a `datetime`, or a `timedelta` from now. A timezone-aware datetime is converted to server local time; a naive one is read as server local time. An idle worker polls every two seconds, so a job starts within a few seconds of its time unless the worker is busy with another:

```python
from stk.tasks import enqueue_at

await enqueue_at(timedelta(minutes=10), "send_report", user_id=user.id)
await enqueue_at(reminder.due_at, "send_report", user_id=user.id)
```

A job that repeats adds its next run to its own session with `job_at`, which takes the same arguments and returns the unsaved row. The next run then commits together with this one, so a failed attempt that is retried never queues it twice:

```python
from stk.tasks import job, job_at


@job
async def weekly_digest(session, user_id):
    ...
    session.add(job_at(timedelta(weeks=1), "weekly_digest", user_id=user_id))
```

The chain ends when a run fails its last attempt, and `/jobs` shows it as `failed`. For work on a fixed clock that must never stop, run a command from cron or a systemd timer.

The job is named after its function, so renaming the function strands rows already queued under the old name. The payload is stored as JSON: pass ids, not model instances. `enqueue` commits in its own session, so a request that rolls back afterwards still leaves the job queued.

The worker runs one job at a time and commits the job's writes together with marking it `done`. A job that raises is rolled back, its traceback is stored, and it is retried after 30 seconds, then 60, until its third attempt fails and it stays `failed`. Write jobs to be safe to run twice: a worker that dies mid-job leaves it `running`, and any worker requeues it once its claim runs out, which is the claiming worker's `--timeout` (3600 seconds) plus a minute. Workers check for such jobs between jobs, at most once a minute. A worker whose claim ran out discards its job's writes when it finishes, so two runs never both commit. Jobs run inside the app context, so `current_app` works. A job still running at `--timeout` is cancelled and counts as a failed attempt. Stopping the worker with SIGTERM or Ctrl-C hands the current job back without spending an attempt. With `STK_ENV=development`, the worker restarts itself between jobs when a module it loaded from the app or stk changes on disk, so it never runs yesterday's code. An app's own long-running command can do the same: pass `until=` to `work()`, or call `changed_source(root, ...)` from `stk.cli.base`, which returns the first changed file.

On PostgreSQL, run as many workers as you like: each claim uses `FOR UPDATE SKIP LOCKED`. SQLite has one writer at a time, so run a single worker there.

Admins see every job, its payload, and its last error at `/jobs`. Done jobs stay in the table; delete old rows yourself if they pile up. In tests, `await run_next()` runs one due job and returns `False` when none is due.

`uv run stk cleanup-sessions` deactivates expired sessions and deletes rows older than 30 days. Run it from cron or a systemd timer.

## Notifications

The bell and the `/api/notifications` routes are opt-in: add `stk.notification` to the app's extensions (`import stk.notification`, then `extensions=[stk.notification, ...]`). Apps made by `stk init` start with it listed. Without it stk claims none of those paths, so an app can serve its own. `notify` stores rows either way.

`notify` stores a notification for one user in `stk_notification`, then pushes it to that user's open sockets, where it lands in the bell in the app bar:

```python
from stk.notification import notify

await notify(
    user.id, "Export ready", link="/exports/3", kind="export", body="March invoices"
)
```

Only `user_id` and `title` are required. `link` must be a same-origin path (`/exports/3`); anything else raises `ValueError`, because the bell navigates to it. `kind` is a free label for your own filtering. Pass `session=` to make the notification part of your transaction: it is stored and pushed when you commit, and dropped if you roll back. Without it, `notify` commits on its own session, so call it after your own commit. It reaches open sockets the same way from a request, a durable job in `stk worker`, or `stk shell`.

The signed-in user reads and clears their own notifications; no endpoint returns another user's:

| Endpoint | Returns |
|---|---|
| `GET /api/notifications?page=&per_page=` | `{items, total, perPage}`, newest first, 20 per page, at most 100 |
| `GET /api/notifications/unread` | `{count}` |
| `POST /api/notifications/<id>/read` | marks one read; 404 if it is not yours |
| `POST /api/notifications/read` | marks all read |

Items are `{id, kind, title, body, link, created_at, read_at}`. The POSTs need CSRF and a JSON object body (`{}`), like every `/api/` mutation.

## WebSockets

Signed-in pages connect to `/ws` automatically through `layoutMixin`. Push a message that is not stored to one user with `broadcast`:

```python
from stk.websocket import broadcast

await broadcast({"type": "progress", "done": 40}, user_id=user.id)
await broadcast(
    {"type": "saved"}, user_id=user.id, session=g.db_session
)  # sent at commit
```

There is no broadcast-to-everyone: every message names its recipient. `{type: 'notification'}` messages go to the bell; override `_onWsMessage(msg)` in your page's methods for your own types. `Activity.register()` stores audit events and does not broadcast.

The endpoint enforces:

- an `Origin` matching `STK_PUBLIC_URL` (or the request host), overridable with `STK_WS_ALLOWED_ORIGINS`
- a signed-in session, rechecked every `STK_WS_AUTH_INTERVAL` seconds (5), so logout or deactivation closes the socket
- at most `STK_WS_CONNECTIONS_PER_USER` (5) and `STK_WS_MAX_CONNECTIONS` (1000) connections
- at most `STK_WS_MESSAGE_LIMIT` (60) client messages per minute, each up to `STK_WS_MESSAGE_SIZE` (65536) bytes
- a send queue of `STK_WS_QUEUE_SIZE` (32); a client that falls behind is disconnected

These are app config values: set them on your `Config` class, not in `.env`.

`broadcast` writes a row to `stk_message`, and every server process polls that table while it holds sockets, so a message reaches the user from any process: another uvicorn worker, `stk worker`, or `stk shell`. Delivery lags up to a quarter second. With `session=`, the message joins that transaction and is not sent on rollback. Rows are deleted after a minute, and a reconnecting socket does not replay earlier messages. Every call is a database write, so throttle progress updates to a few per second.
