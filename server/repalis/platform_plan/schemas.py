from typing import Literal

from pydantic import Field, model_validator

from repalis.kit.schemas import Schema

PlatformPlanInterval = Literal["month", "year"] | None


class PlatformPlanInputBase(Schema):
    name: str = Field(min_length=1, max_length=120)
    tier: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    recurring_interval: PlatformPlanInterval = None
    price_amount: int = Field(default=0, ge=0, le=100_000_00)
    price_currency: str = Field(default="usd", min_length=3, max_length=3)
    fee_percent: int = Field(default=500, ge=0, le=5000)
    fee_fixed: int = Field(default=50, ge=0, le=10000)
    subscription_fee_percent: int = Field(default=0, ge=0, le=5000)
    features: list[str] = Field(default_factory=list)
    highlight: bool = False
    is_active: bool = True
    is_default: bool = False
    is_custom: bool = False
    display_order: int = Field(default=0, ge=0, le=10_000)

    @model_validator(mode="after")
    def validate_plan_rules(self) -> "PlatformPlanInputBase":
        self.name = self.name.strip()
        self.tier = (self.tier or "").strip() or self.name
        self.price_currency = self.price_currency.lower()
        if self.description is not None:
            self.description = self.description.strip() or None
        self.features = [f.strip() for f in self.features if f and f.strip()]

        if self.price_amount > 0 and self.recurring_interval not in ("month", "year"):
            raise ValueError(
                "Paid plans must specify a recurring interval (monthly or yearly)."
            )
        if self.price_amount == 0 and self.recurring_interval is not None:
            self.recurring_interval = None

        if self.is_default:
            if self.price_amount != 0:
                raise ValueError("Default base plan must be Free ($0.00).")
            if not self.is_active:
                raise ValueError("Default base plan must be active.")
            if self.is_custom:
                raise ValueError("Default base plan cannot be marked Custom/Hidden.")

        return self


class PlatformPlanCreate(PlatformPlanInputBase):
    pass


class PlatformPlanUpdate(PlatformPlanInputBase):
    sync_existing_fees: bool = True
