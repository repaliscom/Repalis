import uuid
from typing import Any

import structlog

from repalis.checkout.repository import CheckoutRepository
from repalis.checkout.service import NotConfirmedCheckout
from repalis.checkout.service import checkout as checkout_service
from repalis.exceptions import RepalisError
from repalis.logging import Logger
from repalis.models import Checkout, Order, Organization, Payment
from repalis.models.checkout import CheckoutStatus
from repalis.models.payment import PaymentStatus, PaymentTrigger
from repalis.order.repository import OrderRepository
from repalis.order.service import order as order_service
from repalis.organization.repository import OrganizationRepository
from repalis.payment.service import payment as payment_service
from repalis.postgres import AsyncSession
from repalis.transaction.service.payment import (
    payment_transaction as payment_transaction_service,
)
from repalis.worker import enqueue_job

log: Logger = structlog.get_logger()


class RazorpayUnresolvedPaymentError(RepalisError):
    def __init__(self, processor_id: str) -> None:
        super().__init__(
            f"Received Razorpay payment {processor_id} that cannot be resolved to an organization."
        )


def _extract_notes(payment_data: dict[str, Any]) -> dict[str, str]:
    raw = payment_data.get("notes")
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items() if v is not None}
    return {}


async def resolve_checkout(
    session: AsyncSession, payment_data: dict[str, Any]
) -> Checkout | None:
    notes = _extract_notes(payment_data)
    checkout_id_raw = notes.get("checkout_id")
    if checkout_id_raw:
        try:
            checkout_uuid = uuid.UUID(checkout_id_raw)
        except ValueError:
            checkout_uuid = None
        if checkout_uuid is not None:
            repository = CheckoutRepository.from_session(session)
            checkout = await repository.get_by_id(
                checkout_uuid, options=repository.get_eager_options()
            )
            if checkout is not None:
                return checkout

    rzp_order_id = payment_data.get("order_id")
    if isinstance(rzp_order_id, str) and rzp_order_id:
        repository = CheckoutRepository.from_session(session)
        statement = (
            repository.get_base_statement()
            .where(
                Checkout.payment_processor_metadata["order_id"].astext == rzp_order_id
            )
            .options(*repository.get_eager_options())
        )
        checkout = await repository.get_one_or_none(statement)
        if checkout is not None:
            return checkout

    return None


async def resolve_organization(
    session: AsyncSession,
    payment_data: dict[str, Any],
    checkout: Checkout | None,
) -> Organization:
    if checkout is not None:
        return checkout.organization
    notes = _extract_notes(payment_data)
    org_id_raw = notes.get("organization_id")
    if org_id_raw:
        try:
            org_uuid = uuid.UUID(org_id_raw)
        except ValueError:
            org_uuid = None
        if org_uuid is not None:
            repository = OrganizationRepository.from_session(session)
            org = await repository.get_by_id(
                org_uuid, include_deleted=True, include_blocked=True
            )
            if org is not None:
                return org
    raise RazorpayUnresolvedPaymentError(str(payment_data.get("id", "unknown")))


async def resolve_order(
    session: AsyncSession,
    payment_data: dict[str, Any],
    checkout: Checkout | None,
) -> Order | None:
    order_repository = OrderRepository.from_session(session)
    notes = _extract_notes(payment_data)
    if (order_id_raw := notes.get("order_id")) is not None:
        try:
            order_uuid = uuid.UUID(order_id_raw)
        except ValueError:
            order_uuid = None
        if order_uuid is not None:
            order = await order_repository.get_by_id(
                order_uuid, options=order_repository.get_eager_options()
            )
            if order is not None:
                return order
    if checkout is not None:
        return await order_repository.get_earliest_by_checkout_id(
            checkout.id, options=order_repository.get_eager_options()
        )
    return None


async def handle_success(
    session: AsyncSession,
    payment_data: dict[str, Any],
    *,
    checkout: Checkout | None = None,
) -> Payment:
    if checkout is None:
        checkout = await resolve_checkout(session, payment_data)
    organization = await resolve_organization(session, payment_data, checkout)
    order = await resolve_order(session, payment_data, checkout)

    payment = await payment_service.upsert_from_razorpay_payment(
        session,
        payment_data,
        organization,
        checkout,
        order,
        trigger=PaymentTrigger.purchase if checkout is not None else None,
        status=PaymentStatus.succeeded,
    )

    await payment_transaction_service.create_razorpay_payment(
        session,
        payment_data=payment_data,
        payment=payment,
        checkout=checkout,
        order=order,
    )

    if checkout is not None:
        if checkout.status not in {CheckoutStatus.confirmed, CheckoutStatus.succeeded}:
            raise NotConfirmedCheckout(checkout)
        enqueue_job(
            "checkout.success",
            checkout_id=checkout.id,
            payment_id=payment.id,
            payment_method_id=None,
        )
    elif order is not None:
        enqueue_job(
            "order.paid",
            order_id=order.id,
            payment_id=payment.id,
        )

    return payment


async def handle_failure(
    session: AsyncSession,
    payment_data: dict[str, Any],
    *,
    checkout: Checkout | None = None,
) -> Payment:
    if checkout is None:
        checkout = await resolve_checkout(session, payment_data)
    organization = await resolve_organization(session, payment_data, checkout)
    order = await resolve_order(session, payment_data, checkout)

    payment = await payment_service.upsert_from_razorpay_payment(
        session,
        payment_data,
        organization,
        checkout,
        order,
        trigger=PaymentTrigger.purchase if checkout is not None else None,
        status=PaymentStatus.failed,
    )

    if checkout is not None:
        await checkout_service.handle_failure(session, checkout, payment=payment)

    if order is not None:
        await order_service.handle_payment_failure(session, order)

    return payment
