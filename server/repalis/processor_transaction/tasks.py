from repalis.enums import PaymentProcessor
from repalis.payment_gateway.service import payment_gateway
from repalis.worker import AsyncSessionMaker, CronTrigger, TaskPriority, actor

from .service import processor_transaction as processor_transaction_service


@actor(
    actor_name="processor_transaction.sync_stripe",
    cron_trigger=CronTrigger(minute=5),
    priority=TaskPriority.LOW,
)
async def sync_stripe() -> None:
    async with AsyncSessionMaker() as session:
        if not await payment_gateway.is_processor_enabled(
            session, PaymentProcessor.stripe
        ):
            return
        creds = await payment_gateway.get_effective_credentials(
            session, PaymentProcessor.stripe
        )
        if not payment_gateway.is_configured_with_creds(
            PaymentProcessor.stripe, creds
        ):
            return
        await processor_transaction_service.sync_stripe(session)
