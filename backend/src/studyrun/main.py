from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from studyrun.ai.llm import AnthropicLLM
from studyrun.content.worker import run_worker
from studyrun.db import make_engine, make_session_factory
from studyrun.deps import get_settings
from studyrun.exam.worker import run_exam_workers
from studyrun.routes import (
    booklets,
    costs,
    exam,
    health,
    items,
    mock,
    modules,
    plan,
    practice,
    preferences,
    progress,
    runs,
    subjects,
)


def create_app() -> FastAPI:
    settings = get_settings()
    engine = make_engine(settings)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = asyncio.Event()
        worker = exam_workers = None
        if settings.worker_enabled:
            llm = AnthropicLLM(settings)
            worker = asyncio.create_task(run_worker(session_factory, llm, stop, settings=settings))
            exam_workers = asyncio.create_task(
                run_exam_workers(session_factory, llm, stop, settings=settings)
            )
        yield
        stop.set()
        if exam_workers is not None:
            # A model call can stream for minutes; the pod's grace period is 30 s.
            exam_workers.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await exam_workers
        if worker is not None:
            await worker
        await engine.dispose()

    app = FastAPI(title="studyrun", lifespan=lifespan)
    app.state.engine = engine
    app.state.session_factory = session_factory

    api = APIRouter(prefix="/api")
    api.include_router(health.router)
    api.include_router(modules.router)
    api.include_router(booklets.router)
    api.include_router(runs.router)
    api.include_router(items.router)
    api.include_router(costs.router)
    api.include_router(subjects.router)
    api.include_router(plan.router)
    api.include_router(mock.router)
    api.include_router(progress.router)
    api.include_router(preferences.router)
    api.include_router(exam.router)
    api.include_router(practice.router)
    app.include_router(api)
    return app


app = create_app()
