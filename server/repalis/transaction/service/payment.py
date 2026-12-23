from typing import Any
from uuid import UUID

import stripe as stripe_lib
import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from repalis.integrations.stripe.service import stripe as stripe_service
from repalis.integrations.stripe.utils import get_expandable_id
from repalis.kit.math import repalis_round
from repalis.logging import Logger
from repalis.models import Checkout, Order, Payment, Transaction
from repalis.models.transaction import Processor, ProcessorFeeType, TransactionType
from repalis.postgres import AsyncSession
from repalis.worker import enqueue_job

from .base import BaseTransactionService, BaseTransactionServiceError

log: Logger = structlog.get_logger()


class PaymentTransactionError(BaseTransactionServiceError): ...


class BalanceTransactionNotAvailableError(PaymentTransactionError):
    def __init__(self, charge_id: str) -> None:
        message = f"Balance transaction not available for charge {charge_id}"
        super().__init__(message)


class PaymentTransactionService(BaseTransactionService):
    async def get_by_charge_id(
        self, session: AsyncSession, charge_id: str
    ) -> Transaction | None:
        statement = select(Transaction).where(
            Transaction.type == TransactionType.payment,
            Transaction.charge_id == charge_id,
        )
        result = await session.execute(statement)
        return result.scalar_one_or_none()

    async def get_by_order_id(
        self, session: AsyncSession, order_id: UUID
    ) -> Transaction | None:
        return await self.get_by(
            session,
            type=TransactionType.payment,
            order_id=order_id,
        )

    async def create_payment(
        self, session: AsyncSession, *, charge: stripe_lib.Charge
    ) -> Transaction:
        # Make sure we don't already have this transaction
        existing_transaction = await self.get_by_charge_id(session, charge.id)
        if existing_transaction is not None:
            return existing_transaction

        # We need the balance transaction to have the actual settlement amount
        if charge.balance_transaction is None:
            raise BalanceTransactionNotAvailableError(charge.id)

        balance_transaction = await stripe_service.get_balance_transaction(
            get_expandable_id(charge.balance_transaction)
        )

        # Retrieve tax amount and country
        tax_amount = 0
        tax_country = None
        tax_state = None
        # Repalis Custom Checkout sets tax info in metadata
        if "tax_amount" in charge.metadata:
            tax_amount = int(charge.metadata["tax_amount"])
            tax_country = charge.metadata["tax_country"]
            tax_state = charge.metadata.get("tax_state")

        settlement_amount = balance_transaction.amount
        settlement_currency = balance_transaction.currency
        exchange_rate = balance_transaction.exchange_rate or 1.0
        settlement_tax_amount = repalis_round(tax_amount * exchange_rate)

        risk = getattr(charge, "outcome", None) or {}
        transaction = Transaction(
            type=TransactionType.payment,
            processor=Processor.stripe,
            currency=settlement_currency,
            amount=settlement_amount - settlement_tax_amount,
            account_currency=settlement_currency,
            account_amount=settlement_amount - settlement_tax_amount,
            tax_amount=settlement_tax_amount,
            tax_country=tax_country,
            tax_state=tax_state if tax_country in {"US", "CA"} else None,
            presentment_currency=charge.currency,
            presentment_amount=charge.amount - tax_amount,
            presentment_tax_amount=tax_amount,
            exchange_rate=exchange_rate,
            charge_id=charge.id,
            risk_level=risk.get("risk_level"),
            risk_score=risk.get("risk_score"),
            # Filled when we handle the invoice
            order=None,
            payment_customer=None,
            # Legacy fields for pledges
            pledge=None,
        )

        session.add(transaction)
        try:
            await session.flush()
        except IntegrityError:
            # This means another worker has created the transaction after we checked for it
            existing_transaction = await self.get_by_charge_id(session, charge.id)
            if existing_transaction is not None:
                log.warning(
                    "Transaction already exists for charge, returning existing transaction",
                    charge_id=charge.id,
                    transaction_id=existing_transaction.id,
                )
                return existing_transaction
            raise

        # Enqueue fees creation
        enqueue_job("processor_fee.create_payment_fees", transaction.id)

        return transaction

    async def create_razorpay_payment(
        self,
        session: AsyncSession,
        *,
        payment_data: dict[str, Any],
        payment: Payment | None = None,
        checkout: Checkout | None = None,
        order: Order | None = None,
    ) -> Transaction:
        charge_id = str(payment_data["id"])
        existing_transaction = await self.get_by_charge_id(session, charge_id)
        if existing_transaction is not None:
            return existing_transaction

        notes = payment_data.get("notes") or {}
        tax_amount = 0
        tax_country: str | None = None
        tax_state: str | None = None
        if isinstance(notes, dict) and notes.get("tax_amount") is not None:
            tax_amount = int(notes["tax_amount"])
            tax_country = (
                str(notes["tax_country"])
                if notes.get("tax_country") is not None
                else None
            )
            tax_state = (
                str(notes["tax_state"]) if notes.get("tax_state") is not None else None
            )
        elif checkout is not None:
            tax_amount = checkout.tax_amount or 0
            if checkout.customer_billing_address is not None:
                tax_country = checkout.customer_billing_address.country
                tax_state = checkout.customer_billing_address.get_unprefixed_state()

        total_amount = int(payment_data.get("amount", 0))
        currency = str(payment_data.get("currency", "inr")).lower()
        net_amount = max(0, total_amount - tax_amount)

        transaction = Transaction(
            type=TransactionType.payment,
            processor=Processor.razorpay,
            currency=currency,
            amount=net_amount,
            account_currency=currency,
            account_amount=net_amount,
            tax_amount=tax_amount,
            tax_country=tax_country,
            tax_state=tax_state if tax_country in {"US", "CA"} else None,
            presentment_currency=currency,
            presentment_amount=net_amount,
            presentment_tax_amount=tax_amount,
            exchange_rate=1.0,
            charge_id=charge_id,
            order=order,
            payment_customer=order.customer if order is not None else None,
            pledge=None,
        )
        session.add(transaction)
        try:
            await session.flush()
        except IntegrityError:
            existing_transaction = await self.get_by_charge_id(session, charge_id)
            if existing_transaction is not None:
                return existing_transaction
            raise

        processor_fee = int(payment_data.get("fee") or 0)
        if processor_fee > 0:
            fee_tx = Transaction(
                type=TransactionType.processor_fee,
                processor=Processor.razorpay,
                processor_fee_type=ProcessorFeeType.payment,
                currency=currency,
                amount=-processor_fee,
                account_currency=currency,
                account_amount=-processor_fee,
                tax_amount=0,
                incurred_by_transaction=transaction,
            )
            session.add(fee_tx)
            await session.flush()

        return transaction


payment_transaction = PaymentTransactionService(Transaction)
