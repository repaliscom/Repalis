import uuid
from typing import Annotated, Any

import structlog
from dramatiq import Retry

from repalis.checkout.service import NotConfirmedCheckout
from repalis.external_event.service import external_event as external_event_service
from repalis.logging import Logger
from repalis.observability.task_logging import LoggableField
from repalis.refund.service import refund as refund_service
from repalis.worker import AsyncSessionMaker, TaskPriority, actor, can_retry

from . import payment

log: Logger = structlog.get_logger()


def _extract_entity(data: dict[str, Any], entity_key: str) -> dict[str, Any] | None:
    payload = data.get("payload")
    if not isinstance(payload, dict):
        return None
    wrapper = payload.get(entity_key)
    if not isinstance(wrapper, dict):
        return None
    entity = wrapper.get("entity")
    if not isinstance(entity, dict):
        return None
    return entity


@actor(
    actor_name="razorpay.webhook.payment.captured",
    priority=TaskPriority.HIGH,
)
async def payment_captured(event_id: Annotated[uuid.UUID, LoggableField]) -> None:
    async with AsyncSessionMaker() as session:
        async with external_event_service.handle_razorpay(session, event_id) as event:
            payment_entity = _extract_entity(event.data, "payment")
            if payment_entity is None:
                log.warning("razorpay.webhook.missing_payment", event_id=str(event_id))
                return
            try:
                await payment.handle_success(session, payment_entity)
            except NotConfirmedCheckout as exc:
                if can_retry():
                    raise Retry() from exc
                raise


@actor(
    actor_name="razorpay.webhook.payment.failed",
    priority=TaskPriority.HIGH,
)
async def payment_failed(event_id: Annotated[uuid.UUID, LoggableField]) -> None:
    async with AsyncSessionMaker() as session:
        async with external_event_service.handle_razorpay(session, event_id) as event:
            payment_entity = _extract_entity(event.data, "payment")
            if payment_entity is None:
                log.warning("razorpay.webhook.missing_payment", event_id=str(event_id))
                return
            await payment.handle_failure(session, payment_entity)


@actor(
    actor_name="razorpay.webhook.refund.processed",
    priority=TaskPriority.HIGH,
)
async def refund_processed(event_id: Annotated[uuid.UUID, LoggableField]) -> None:
    async with AsyncSessionMaker() as session:
        async with external_event_service.handle_razorpay(session, event_id) as event:
            refund_entity = _extract_entity(event.data, "refund")
            if refund_entity is None:
                log.warning("razorpay.webhook.missing_refund", event_id=str(event_id))
                return
            await refund_service.upsert_from_razorpay(
                session, razorpay_refund=refund_entity
            )


@actor(
    actor_name="razorpay.webhook.refund.failed",
    priority=TaskPriority.HIGH,
)
async def refund_failed(event_id: Annotated[uuid.UUID, LoggableField]) -> None:
    async with AsyncSessionMaker() as session:
        async with external_event_service.handle_razorpay(session, event_id) as event:
            refund_entity = _extract_entity(event.data, "refund")
            if refund_entity is None:
                log.warning("razorpay.webhook.missing_refund", event_id=str(event_id))
                return
            await refund_service.upsert_from_razorpay(
                session, razorpay_refund=refund_entity
            )
