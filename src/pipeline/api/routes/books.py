from fastapi import APIRouter, HTTPException, Query

from pipeline.api.deps import FiltersDep, SessionDep
from pipeline.api.schemas import BookOut, ChangeOut
from pipeline.catalog.search import search_books
from pipeline.catalog.store import latest_changes
from pipeline.db.models import Book, Change

router = APIRouter(tags=["books"])


@router.get("/books", response_model=list[BookOut])
def list_books(
    filters: FiltersDep, session: SessionDep, limit: int = Query(20, ge=1, le=100)
) -> list[Book]:
    return search_books(session, filters, limit=limit)


@router.get("/books/{upc}", response_model=BookOut)
def get_book(upc: str, session: SessionDep) -> Book:
    book = session.get(Book, upc)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return book


@router.get("/changes", response_model=list[ChangeOut])
def list_changes(session: SessionDep, limit: int = Query(50, ge=1, le=200)) -> list[Change]:
    return latest_changes(session, limit=limit)
