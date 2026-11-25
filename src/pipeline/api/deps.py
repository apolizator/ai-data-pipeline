"""Shared state for the routes: settings, the database, and lazily built LLM and retriever."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session, sessionmaker

from pipeline.catalog.search import SearchFilters, list_categories, normalize_category, parse_query
from pipeline.config import Settings
from pipeline.db.session import open_db
from pipeline.llm.base import LLMClient
from pipeline.llm.factory import get_llm
from pipeline.rag.retrievers import Retriever, build_retriever


@dataclass
class AppState:
    settings: Settings
    llm: LLMClient | None = None
    retriever: Retriever | None = None
    session_factory: sessionmaker[Session] | None = None

    def sessions(self) -> sessionmaker[Session]:
        if self.session_factory is None:
            self.session_factory = open_db(self.settings)
        return self.session_factory

    def llm_client(self) -> LLMClient:
        if self.llm is None:
            self.llm = get_llm(self.settings)
        return self.llm

    def retriever_client(self) -> Retriever:
        if self.retriever is None:
            self.retriever = build_retriever(self.settings)
        return self.retriever


def get_state(request: Request) -> AppState:
    return request.app.state.pipeline


StateDep = Annotated[AppState, Depends(get_state)]


def get_session(state: StateDep) -> Iterator[Session]:
    with state.sessions()() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def book_filters(
    state: StateDep,
    session: SessionDep,
    q: str | None = Query(None, description='Plain English, e.g. "poetry under 20".'),
    category: str | None = None,
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    min_rating: int | None = Query(None, ge=1, le=5),
    in_stock: bool | None = None,
) -> SearchFilters:
    """Filters from `q`, with any explicit parameter taking priority."""
    categories = list_categories(session)
    base = parse_query(q, state.llm_client(), categories) if q else SearchFilters()
    explicit = {
        "category": (normalize_category(category, categories) or category) if category else None,
        "min_price": min_price,
        "max_price": max_price,
        "min_rating": min_rating,
        "in_stock": in_stock,
    }
    return base.model_copy(update={k: v for k, v in explicit.items() if v is not None})


FiltersDep = Annotated[SearchFilters, Depends(book_filters)]
