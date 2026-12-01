import io
import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlmodel import Session, col, select

from app.auth import get_current_user
from app.config import Settings, get_settings
from app.db import get_session
from app.extraction import Extractor, get_extractor
from app.models import Order, User
from app.orders import (
    FIELDS,
    STATUS_REVIEWED,
    apply_extraction,
    apply_manual_update,
    compute_status,
    set_manual_value,
)
from app.schemas import OrderCreate, OrderRead, OrderUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orders", tags=["orders"])


def get_owned_order(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Order:
    order = session.get(Order, order_id)
    # Someone else's order answers exactly like a missing one, so an id
    # cannot be used to learn that an order exists.
    if order is None or order.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return order


@router.post("", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Order:
    """Create an order by hand. Values run through the same checks as an upload."""
    order = Order(user_id=user.id)
    values = payload.model_dump()
    for field in FIELDS:
        set_manual_value(order, field, values[field])
    order.status = compute_status(order)
    session.add(order)
    session.commit()
    session.refresh(order)
    return order


def _page_count(data: bytes) -> int | None:
    """Count pages, or None if this reader cannot tell.

    A PDF this reader cannot open is not rejected here: faxes are often
    slightly malformed and the model may still read them.
    """
    try:
        reader = PdfReader(io.BytesIO(data))
        encrypted = reader.is_encrypted
        pages = None if encrypted else len(reader.pages)
    except (PdfReadError, ValueError, KeyError, RecursionError):
        return None
    if encrypted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The PDF is password-protected.",
        )
    return pages


@router.post("/upload", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def upload_order(
    file: UploadFile = File(description="A PDF order, such as a scanned fax."),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    extractor: Extractor = Depends(get_extractor),
    settings: Settings = Depends(get_settings),
) -> Order:
    """Extract the order fields from a PDF, check them, and save the order.

    A value that fails a check is saved and flagged in `field_details`. A field
    the document does not contain is saved as null. If the PDF cannot be
    processed at all, nothing is saved.
    """
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The file is larger than {settings.max_upload_mb} MB.",
        )
    # The PDF header may be preceded by a little junk, which fax software does add.
    if b"%PDF-" not in data[:1024]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The file is not a PDF.",
        )
    pages = _page_count(data)
    if pages is not None and pages > settings.max_upload_pages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"The PDF has {pages} pages; the limit is {settings.max_upload_pages}.",
        )

    # ExtractionError is turned into a 422 or 502 by the handlers in app/main.py.
    extraction = extractor.extract(data)

    order = Order(user_id=user.id, source_filename=(file.filename or "")[:255] or None)
    apply_extraction(order, extraction)
    session.add(order)
    session.commit()
    session.refresh(order)
    issue_codes = sorted(
        {code for detail in order.field_details.values() for code in detail["issues"]}
    )
    logger.info(
        "order created from upload id=%s status=%s pages=%s issues=%s document_issues=%s",
        order.id,
        order.status,
        pages,
        issue_codes,
        order.document_issues,
    )
    return order


@router.get("", response_model=list[OrderRead])
def list_orders(
    status_filter: Literal["complete", "needs_review", "reviewed"] | None = Query(
        default=None, alias="status"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Order]:
    query = select(Order).where(Order.user_id == user.id)
    if status_filter:
        query = query.where(Order.status == status_filter)
    query = query.order_by(col(Order.created_at).desc()).offset(offset).limit(limit)
    return list(session.exec(query).all())


@router.get("/{order_id}", response_model=OrderRead)
def read_order(order: Order = Depends(get_owned_order)) -> Order:
    return order


@router.patch("/{order_id}", response_model=OrderRead)
def update_order(
    payload: OrderUpdate,
    order: Order = Depends(get_owned_order),
    session: Session = Depends(get_session),
) -> Order:
    """Correct values by hand, or confirm them with `status: reviewed`.

    Only the fields sent are touched. A changed value is re-checked and its
    document evidence is dropped; a value sent back unchanged keeps its evidence.
    """
    sent = payload.model_dump(exclude_unset=True)
    mark_reviewed = sent.pop("status", None) == STATUS_REVIEWED
    apply_manual_update(order, sent)
    if mark_reviewed:
        order.status = STATUS_REVIEWED
    session.add(order)
    session.commit()
    session.refresh(order)
    return order


@router.delete("/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_order(
    order: Order = Depends(get_owned_order),
    session: Session = Depends(get_session),
) -> None:
    session.delete(order)
    session.commit()
