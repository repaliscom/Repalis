from sqlalchemy import Boolean, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from repalis.kit.db.models import RecordModel


class PlatformPlan(RecordModel):
    """Owner-managed platform billing plan offered to seller organizations."""

    __tablename__ = "platform_plans"
    __table_args__ = (
        Index(
            "ix_platform_plans_is_default_active",
            "is_default",
            unique=True,
            postgresql_where=text("is_default IS TRUE AND deleted_at IS NULL"),
        ),
        Index(
            "ix_platform_plans_active_order",
            "is_active",
            "display_order",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    tier: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    recurring_interval: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    price_amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="usd"
    )
    fee_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    fee_fixed: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    subscription_fee_percent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    features: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    highlight: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    @property
    def platform_fee_tuple(self) -> tuple[int, int, int]:
        return (self.fee_percent, self.fee_fixed, self.subscription_fee_percent)

    @property
    def is_free(self) -> bool:
        return self.price_amount == 0
