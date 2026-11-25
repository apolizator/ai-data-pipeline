from pathlib import PurePath

from fastapi import APIRouter, HTTPException, Response, UploadFile, status
from sqlalchemy import select

from pipeline.api.deps import SessionDep, StateDep
from pipeline.api.schemas import InvoiceOut, InvoiceUploadOut
from pipeline.db.models import Invoice
from pipeline.extraction.service import process_invoice

router = APIRouter(tags=["invoices"])


@router.post("/invoices", response_model=InvoiceUploadOut, status_code=status.HTTP_201_CREATED)
def upload_invoice(
    file: UploadFile,
    response: Response,
    state: StateDep,
    session: SessionDep,
) -> InvoiceUploadOut:
    """Upload an invoice PDF. The same file twice returns the stored invoice (200)."""
    limit = state.settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)  # one byte past the limit is enough to know
    if len(data) > limit:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File is larger than {state.settings.max_upload_mb} MB.",
        )
    name = PurePath(file.filename or "upload.pdf").name[:255]
    invoice, created = process_invoice(
        session, name, data, state.llm_client(), state.settings.invoice_fixtures_dir
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return InvoiceUploadOut(invoice=InvoiceOut.model_validate(invoice), duplicate=not created)


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(session: SessionDep) -> list[Invoice]:
    return list(session.scalars(select(Invoice).order_by(Invoice.id)))


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: int, session: SessionDep) -> Invoice:
    invoice = session.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice
