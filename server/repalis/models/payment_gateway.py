import json
from typing import Any

from sqlalchemy import Boolean, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from repalis.enums import PaymentProcessor
from repalis.kit.db.models import RecordModel
from repalis.kit.encryption import EncryptedString, EncryptedStringType
from repalis.kit.extensions.sqlalchemy.types import StringEnum

PAYMENT_GATEWAY_CREDENTIALS_CONTEXT = {
    "table": "payment_gateways",
    "column": "credentials_encrypted",
}


class PaymentGateway(RecordModel):
    """Platform-level payment gateway configuration managed from Backoffice."""

    __tablename__ = "payment_gateways"
    __table_args__ = (
        Index(
            "ix_payment_gateways_processor_active",
            "processor",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_payment_gateways_is_default_active",
            "is_default",
            unique=True,
            postgresql_where=text("is_default IS TRUE AND deleted_at IS NULL"),
        ),
    )

    processor: Mapped[PaymentProcessor] = mapped_column(
        StringEnum(PaymentProcessor), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supported_currencies: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    settings_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    credentials_encrypted: Mapped[EncryptedString | None] = mapped_column(
        EncryptedStringType(PAYMENT_GATEWAY_CREDENTIALS_CONTEXT),
        nullable=True,
        default=None,
    )

    async def get_credentials(self) -> dict[str, str]:
        if self.credentials_encrypted is None:
            return {}
        raw = await self.credentials_encrypted.decrypt(id=str(self.id))
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}
        return {str(k): str(v) for k, v in parsed.items() if v is not None}

    async def set_credentials(self, creds: dict[str, str] | None) -> None:
        cleaned = (
            {str(k): str(v).strip() for k, v in creds.items() if str(v).strip()}
            if creds
            else {}
        )
        if not cleaned:
            self.credentials_encrypted = None
            return
        self.credentials_encrypted = await EncryptedString.encrypt(
            json.dumps(cleaned),
            context={**PAYMENT_GATEWAY_CREDENTIALS_CONTEXT, "id": str(self.id)},
        )
