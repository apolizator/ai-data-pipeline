"""Build the FastAPI app. Every route calls the same service functions as the CLI."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from pipeline.api.deps import AppState, SessionDep, StateDep
from pipeline.api.routes import ask, books, export, invoices
from pipeline.api.schemas import HealthOut
from pipeline.config import Settings, get_settings
from pipeline.db.models import Book, Invoice
from pipeline.extraction.pdf import InvalidPDFError, NoTextLayerError
from pipeline.llm.base import ConfigError, LLMClient, LLMError, LLMUnavailableError
from pipeline.llm.factory import provider_label
from pipeline.rag.retrievers import Retriever


def _error(status_code: int):
    async def handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    return handler


def create_app(
    settings: Settings | None = None,
    llm: LLMClient | None = None,
    retriever: Retriever | None = None,
) -> FastAPI:
    state = AppState(settings or get_settings(), llm=llm, retriever=retriever)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        state.sessions()
        yield

    app = FastAPI(title="AI Data Pipeline API", version="0.1.0", lifespan=lifespan)
    app.state.pipeline = state
    for error, status_code in (
        (InvalidPDFError, 400),
        (NoTextLayerError, 400),
        (LLMUnavailableError, 503),
        (ConfigError, 503),
        (LLMError, 502),
    ):
        app.add_exception_handler(error, _error(status_code))

    @app.get("/health", response_model=HealthOut, tags=["service"])
    def health(state: StateDep, session: SessionDep) -> HealthOut:
        return HealthOut(
            status="ok",
            llm=provider_label(state.settings),
            books=session.scalar(select(func.count()).select_from(Book)),
            invoices=session.scalar(select(func.count()).select_from(Invoice)),
        )

    for module in (books, invoices, ask, export):
        app.include_router(module.router)
    return app
