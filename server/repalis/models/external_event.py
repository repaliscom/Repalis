from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

import stripe as stripe_lib
from sqlalchemy import (
    TIMESTAMP,
    Boolean,
    ColumnElement,
    String,
    UniqueConstraint,
    type_coerce,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column

from repalis.kit.db.models.base import RecordModel
from repalis.kit.extensions.sqlalchemy.types import StringEnum


class ExternalEventSource(StrEnum):
    stripe = "stripe"
    razorpay = "razorpay"
    chargeback_stop = "chargeback_stop"
    payment_retry_alert = "payment_retry_alert"
    repalis = "repalis"


class ExternalEvent(RecordModel):
    __tablename__ = "external_events"
    __table_args__ = (UniqueConstraint("source", "external_id"),)

    source: Mapped[ExternalEventSource] = mapped_column(
        StringEnum(ExternalEventSource), nullable=False, index=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True, default=None, index=True
    )
    task_name: Mapped[str] = mapped_column(String, nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    data: Mapped[dict[str, Any]] = mapped_column("data", JSONB, nullable=False)

    @hybrid_property
    def is_handled(self) -> bool:
        return self.handled_at is not None

    @is_handled.inplace.expression
    @classmethod
    def _is_handled_expression(cls) -> ColumnElement[bool]:
        return type_coerce(cls.handled_at.is_not(None), Boolean)

    __mapper_args__ = {
        "polymorphic_on": "source",
    }


class StripeEvent(ExternalEvent):
    source: Mapped[Literal[ExternalEventSource.stripe]] = mapped_column(  # pyright: ignore
        use_existing_column=True, default=ExternalEventSource.stripe
    )

    @property
    def stripe_data(self) -> stripe_lib.Event:
        return stripe_lib.Event.construct_from(self.data, key=None)

    __mapper_args__ = {
        "polymorphic_identity": ExternalEventSource.stripe,
        "polymorphic_load": "inline",
    }


class ChargebackStopEvent(ExternalEvent):
    source: Mapped[Literal[ExternalEventSource.chargeback_stop]] = mapped_column(  # pyright: ignore
        use_existing_column=True, default=ExternalEventSource.chargeback_stop
    )

    __mapper_args__ = {
        "polymorphic_identity": ExternalEventSource.chargeback_stop,
        "polymorphic_load": "inline",
    }


class PaymentRetryAlertEvent(ExternalEvent):
    source: Mapped[Literal[ExternalEventSource.payment_retry_alert]] = mapped_column(  # pyright: ignore
        use_existing_column=True, default=ExternalEventSource.payment_retry_alert
    )

    __mapper_args__ = {
        "polymorphic_identity": ExternalEventSource.payment_retry_alert,
        "polymorphic_load": "inline",
    }


class RepalisSelfEvent(ExternalEvent):
    source: Mapped[Literal[ExternalEventSource.repalis]] = mapped_column(  # pyright: ignore
        use_existing_column=True, default=ExternalEventSource.repalis
    )

    __mapper_args__ = {
        "polymorphic_identity": ExternalEventSource.repalis,
        "polymorphic_load": "inline",
    }


class RazorpayEvent(ExternalEvent):
    source: Mapped[Literal[ExternalEventSource.razorpay]] = mapped_column(  # pyright: ignore
        use_existing_column=True, default=ExternalEventSource.razorpay
    )

    __mapper_args__ = {
        "polymorphic_identity": ExternalEventSource.razorpay,
        "polymorphic_load": "inline",
    }
