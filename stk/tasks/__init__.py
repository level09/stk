"""Async background tasks, and durable jobs that survive a restart.

Usage:
    from stk.tasks import enqueue, job, run_in_background

    await run_in_background(send_welcome_email(user_id=123))  # this process only

    @job
    async def send_report(session, user_id): ...

    await enqueue("send_report", user_id=123)  # `stk worker` runs it
    await enqueue_at(timedelta(days=1), "send_report", user_id=123)  # tomorrow
"""

import asyncio
import logging
import signal
import traceback
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update

import stk.extensions as ext
from stk.tasks.models import Job

logger = logging.getLogger(__name__)

JOBS = {}
_running = None  # the job task `stk worker` is awaiting, for a clean shutdown
TIMEOUT = 3600
POLL_SECONDS = 2
RECOVER_SECONDS = 60
# A live worker cancels its job at its timeout; the grace covers recording that.
LEASE_GRACE = timedelta(seconds=60)


async def run_in_background(coro):
    """Fire-and-forget async task with error logging.

    Use for work that doesn't need a result: emails, webhooks, cache warming, etc.
    The task runs in the current event loop, no extra processes, no Redis.
    """
    task = asyncio.create_task(coro)
    task.add_done_callback(_log_task_exception)
    return task


async def run_with_session(coro_factory):
    """Fire-and-forget async task that gets its own DB session.

    coro_factory is an async callable that takes a session argument:
        async def my_task(session):
            await session.execute(...)

        await run_with_session(my_task)
    """

    async def _wrapper():
        async with ext.async_session_factory() as session:
            try:
                await coro_factory(session)
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    return await run_in_background(_wrapper())


def _log_task_exception(task: asyncio.Task):
    if not task.cancelled() and task.exception():
        logger.error(
            "Background task failed: %s", task.exception(), exc_info=task.exception()
        )


async def cleanup_expired_sessions(max_age=timedelta(hours=8)):
    """Deactivate sessions past `max_age` and delete very old rows.

    `max_age` is the app's SECURITY_SESSION_MAX_AGE: no session outlives it,
    however active. None (no absolute limit) leaves every row's flag alone.
    """
    from stk.user.models import Session

    async with ext.async_session_factory() as session:
        delete_cutoff = datetime.now() - timedelta(days=30)

        if max_age is not None:
            await session.execute(
                update(Session)
                .where(
                    Session.is_active == True,  # noqa: E712
                    Session.created_at < datetime.now() - max_age,
                )
                .values(is_active=False)
            )
        await session.execute(delete(Session).where(Session.created_at < delete_cutoff))
        await session.commit()
        logger.info("Session cleanup complete")


def job(fn):
    """Register an async `fn(session, **payload)` as a durable job named `fn.__name__`."""
    if fn.__name__ in JOBS:
        raise ValueError(f"job {fn.__name__!r} is already registered")
    JOBS[fn.__name__] = fn
    return fn


async def enqueue(name, **payload):
    """Store a job for `stk worker` and return its id. The payload must be JSON."""
    return await enqueue_at(datetime.now(), name, **payload)


def job_at(when, name, /, **payload):
    """An unsaved job that runs no earlier than `when`, for a session of your own.

    `when` is a datetime, or a timedelta from now. Both arguments are
    positional-only, so no payload key can collide with them.
    """
    if name not in JOBS:
        raise ValueError(f"no job named {name!r}: register it with @job")
    if isinstance(when, timedelta):
        when = datetime.now() + when
    elif when.tzinfo is not None:
        # run_after is naive local time, like every datetime stk stores.
        when = when.astimezone().replace(tzinfo=None)
    return Job(name=name, payload=payload, run_after=when)


async def enqueue_at(when, name, /, **payload):
    """Store a job that runs no earlier than `when` (see `job_at`); return its id."""
    async with ext.async_session_factory() as session:
        row = job_at(when, name, **payload)
        session.add(row)
        await session.commit()
        return row.id


def _owned(job_id, lease):
    """The job, only while this worker's claim on it still stands."""
    return update(Job).where(
        Job.id == job_id, Job.status == "running", Job.locked_until == lease
    )


async def _release(job_id, lease, **values):
    async with ext.async_session_factory() as session:
        await session.execute(_owned(job_id, lease).values(locked_until=None, **values))
        await session.commit()


async def run_next(timeout=TIMEOUT):
    """Claim the next due job and run it; False when none is due.

    The job's writes and its `done` mark commit together. A failure rolls the
    job back, records the traceback, and retries after 30s, 60s, ... until
    `max_attempts`, then leaves it `failed`.
    """
    now = datetime.now()
    lease = now + timedelta(seconds=timeout) + LEASE_GRACE
    due = (
        select(Job.id)
        .where(Job.status == "queued", Job.run_after <= now)
        .order_by(Job.run_after)
        .limit(1)
        # ponytail: SQLite drops FOR UPDATE; its single write lock keeps the claim
        # atomic but serializes workers. Run one worker there, PostgreSQL for more.
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    claim = (
        update(Job)
        .where(Job.id == due)
        .values(status="running", attempts=Job.attempts + 1, locked_until=lease)
        .returning(Job.id, Job.name, Job.payload, Job.attempts, Job.max_attempts)
        .execution_options(synchronize_session=False)
    )
    async with ext.async_session_factory() as session:
        claimed = (await session.execute(claim)).one_or_none()
        await session.commit()
    if claimed is None:
        return False

    job_id, name, payload, attempts, max_attempts = claimed
    async with ext.async_session_factory() as session:
        try:
            global _running
            _running = asyncio.create_task(JOBS[name](session, **payload))
            try:
                # wait_for cancels the job itself on timeout or when this is cancelled.
                await asyncio.wait_for(_running, timeout)
            finally:
                _running = None
            done = await session.execute(
                _owned(job_id, lease).values(
                    status="done", locked_until=None, last_error=None
                )
            )
            if done.rowcount != 1:
                # Recovered and handed to another worker meanwhile: its run wins.
                await session.rollback()
                logger.warning("Job %s (%s) lost its claim; discarded", job_id, name)
                return True
            await session.commit()
        except asyncio.CancelledError:
            # Stopped by SIGTERM or Ctrl-C: hand it back without spending an attempt.
            await session.rollback()
            await _release(job_id, lease, status="queued", attempts=attempts - 1)
            raise
        except Exception:
            await session.rollback()
            logger.exception("Job %s (%s) failed", job_id, name)
            retry = attempts < max_attempts
            await _release(
                job_id,
                lease,
                status="queued" if retry else "failed",
                run_after=datetime.now() + timedelta(seconds=30 * 2 ** (attempts - 1)),
                last_error=traceback.format_exc(),
            )
    return True


async def recover():
    """Requeue jobs whose worker died (their lease ran out), or fail them at the cap."""
    stale = (Job.status == "running", Job.locked_until < datetime.now())
    lost = "worker lost: its claim expired before the job finished"
    async with ext.async_session_factory() as session:
        await session.execute(
            update(Job)
            .where(*stale, Job.attempts >= Job.max_attempts)
            .values(status="failed", locked_until=None, last_error=lost)
        )
        await session.execute(
            update(Job)
            .where(*stale)
            .values(status="queued", locked_until=None, last_error=lost)
        )
        await session.commit()


async def work(timeout=TIMEOUT, until=None):
    """Run due jobs one at a time until SIGTERM, Ctrl-C, or `until()` is true.

    `until` is checked between jobs, so a job is never cut short by it.
    """
    stop = asyncio.Event()

    def shutdown():
        # Cancel only the job, never the worker mid-query: it hands the job back
        # and the loop ends at its next check.
        stop.set()
        if _running is not None:
            _running.cancel()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, shutdown)
    try:
        await _drain(timeout, stop, until)
    except asyncio.CancelledError:
        if not stop.is_set():
            raise


async def _drain(timeout, stop, until):
    recovered = None
    while not stop.is_set() and not (until and until()):
        # Also between jobs, so a queue that never empties still recovers.
        if recovered is None or datetime.now() - recovered >= timedelta(
            seconds=RECOVER_SECONDS
        ):
            await recover()
            recovered = datetime.now()
        if not await run_next(timeout):
            try:
                await asyncio.wait_for(stop.wait(), POLL_SECONDS)
            except TimeoutError:
                pass
