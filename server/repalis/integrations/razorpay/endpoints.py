import hashlib
import json

import structlog
from fastapi import Depends, HTTPException, Request

from repalis.enums import PaymentProcessor
from repalis.external_event.service import external_event as external_event_service
from repalis.models.external_event import ExternalEventSource
from repalis.payment_gateway.service import payment_gateway as payment_gateway_service
from repalis.postgres import AsyncSession, get_db_session
from repalis.routing import APIRouter

from .service import razorpay as razorpay_service

log = structlog.get_logger()

router = APIRouter(
    prefix="/integrations/razorpay",
    tags=["integrations_razorpay"],
    include_in_schema=False,
)

IMPLEMENTED_WEBHOOK_EVENTS = {
    "payment.captured",
    "payment.failed",
    "refund.processed",
    "refund.failed",
}


async def enqueue(
    session: AsyncSession, event_id: str, event_payload: dict[str, object]
) -> None:
    event_type = str(event_payload.get("event", "unknown"))
    task_name = f"razorpay.webhook.{event_type}"
    await external_event_service.enqueue(
        session, ExternalEventSource.razorpay, task_name, event_id, event_payload
    )


@router.post("/webhook", status_code=202, name="integrations.razorpay.webhook")
async def webhook(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    rzp_creds = await payment_gateway_service.get_effective_credentials(
        session, PaymentProcessor.razorpay
    )
    if not rzp_creds.get("webhook_secret", "").strip():
        raise HTTPException(
            status_code=503, detail="Razorpay webhook secret is not configured"
        )

    payload_bytes = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not razorpay_service.verify_webhook_signature(
        payload_bytes, signature, credentials=rzp_creds
    ):
        raise HTTPException(
            status_code=401, detail="Invalid Razorpay webhook signature"
        )

    try:
        event_payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if not isinstance(event_payload, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook payload shape")

    event_type = str(event_payload.get("event", ""))
    if event_type not in IMPLEMENTED_WEBHOOK_EVENTS:
        log.debug("razorpay.webhook.unhandled_event", event_type=event_type)
        return

    header_event_id = request.headers.get("X-Razorpay-Event-Id")
    if header_event_id:
        external_id = header_event_id
    else:
        payload_hash = hashlib.sha256(payload_bytes).hexdigest()[:24]
        external_id = f"{event_type}:{payload_hash}"

    await enqueue(session, external_id, event_payload)
