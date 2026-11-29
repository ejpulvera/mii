"""Background analysis (FR-07) with Procrastinate: the queue is a table in PostgreSQL, so no Redis is needed.

The worker runs inside the web process (one Heroku dyno). A failed attempt is retried up to 3 times; after the
last one the case is flagged "Analysis failed" with the reason.
"""

from __future__ import annotations

import asyncio
import logging

import procrastinate
from procrastinate import JobContext, RetryStrategy

from mii.db.session import session_scope
from mii.domain.analysis import MAX_RETRIES
from mii.services import analysis, models_registry
from mii.services.inference_client import InferenceClient
from mii.services.storage import image_store
from mii.settings import Settings

log = logging.getLogger(__name__)


def _connector() -> procrastinate.PsycopgConnector:
    return procrastinate.PsycopgConnector(conninfo=Settings().database_url)


app = procrastinate.App(connector=_connector())
_client: InferenceClient | None = None


def inference() -> InferenceClient:
    global _client
    if _client is None:
        _client = InferenceClient.from_settings()
    return _client


def set_inference(client: InferenceClient | None) -> None:
    """Tests install a fake inference service here."""
    global _client
    _client = client


def run_attempt(case_id: str, attempt: int) -> None:
    """One attempt (attempt 0 is the first run). Re-raises so Procrastinate schedules the retry.

    Problems a retry can't fix (no validated model, an unusable case) flag the case at once instead.
    """
    try:
        with session_scope() as session:
            analysis.run(session, case_id, inference(), image_store(), attempt)
    except Exception as exc:
        permanent = isinstance(exc, (models_registry.ModelNotActive, analysis.AnalysisError))
        final = permanent or attempt >= MAX_RETRIES
        with session_scope() as session:
            analysis.record_failure(session, case_id, str(exc), final=final, attempt=attempt)
        log.warning("analysis of %s failed (attempt %d): %s", case_id, attempt + 1, exc)
        if not permanent:
            raise


@app.task(
    name="analyse_case", queue="analysis", pass_context=True, retry=RetryStrategy(max_attempts=MAX_RETRIES, wait=15)
)
async def analyse_case(context: JobContext, case_id: str) -> None:
    attempt = context.job.attempts if context.job else 0
    await asyncio.to_thread(run_attempt, case_id, attempt)


_worker: asyncio.Task[None] | None = None
_background: set[asyncio.Task[None]] = set()


def run_inline(case_id: str) -> None:
    """Without the PostgreSQL queue (SQLite development, UI tests): the same attempts, run one after another."""
    for attempt in range(MAX_RETRIES + 1):
        try:
            run_attempt(case_id, attempt)
            return
        except Exception:  # noqa: S112 - already recorded by run_attempt; try again
            continue


async def enqueue(case_id: str) -> None:
    """Queue the analysis of a submitted case."""
    if _worker is not None:
        await analyse_case.defer_async(case_id=case_id)
        return
    task = asyncio.create_task(asyncio.to_thread(run_inline, case_id))
    _background.add(task)
    task.add_done_callback(_background.discard)


async def start_worker() -> None:
    """Open the queue and run the worker in this process (called on web start-up)."""
    global _worker
    await app.open_async()

    async def run() -> None:
        await app.run_worker_async(queues=["analysis"], install_signal_handlers=False, concurrency=1)

    _worker = asyncio.create_task(run())


async def stop_worker() -> None:
    global _worker
    if _worker is not None:
        _worker.cancel()
        _worker = None
    await app.close_async()


def queue_enabled() -> bool:
    return Settings().database_url.startswith("postgresql") and Settings().run_worker
