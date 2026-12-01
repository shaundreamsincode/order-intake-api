import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session, col, select

from app.auth import get_current_user
from app.db import get_session
from app.models import Order, User
from app.orders import (
    FIELDS,
    STATUS_REVIEWED,
    apply_manual_update,
    compute_status,
    set_manual_value,
)
from app.schemas import OrderCreate, OrderRead, OrderUpdate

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
