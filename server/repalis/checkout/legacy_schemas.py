from typing import Annotated, Any

from pydantic import MISSING, UUID4, BaseModel, Discriminator, Field, Tag
from pydantic.json_schema import SkipJsonSchema

from repalis.kit.schemas import SetSchemaReference
from repalis.kit.versioning import Omissible
from repalis.product.legacy_schemas import ProductPriceCreateList

from . import schemas
from .schemas import (
    CHECKOUT_PRICES_DESCRIPTION,
    CheckoutPriceCreate,
    CheckoutProductCreate,
)


class CheckoutProductsCreate(schemas.CheckoutProductsCreate):
    """
    Create a new checkout session from a list of products.
    Customers will be able to switch between those products.

    Metadata set on the checkout will be copied
    to the resulting order and/or subscription.
    """

    prices: dict[UUID4, ProductPriceCreateList] | None = Field(  # type: ignore[assignment]
        default=None, description=CHECKOUT_PRICES_DESCRIPTION
    )


CheckoutCreate = Annotated[
    CheckoutProductsCreate
    | SkipJsonSchema[CheckoutProductCreate]
    | SkipJsonSchema[CheckoutPriceCreate],
    SetSchemaReference("CheckoutCreate"),
]


class CheckoutProductPriceUpdateMixin(BaseModel):
    product_price_id: Omissible[UUID4] = Field(
        default=MISSING,
        description=(
            "ID of the product price to checkout. "
            "Must correspond to a price present in the checkout's product list."
        ),
        deprecated=(
            "Use `product_id` unless you have a product with legacy pricing "
            "including several recurring intervals."
        ),
    )


class CheckoutUpdate(CheckoutProductPriceUpdateMixin, schemas.CheckoutUpdate):
    """Update an existing checkout session using an access token."""


class CheckoutUpdatePublic(
    CheckoutProductPriceUpdateMixin, schemas.CheckoutUpdatePublic
):
    """Update an existing checkout session using the client secret."""


class CheckoutConfirmStripe(
    CheckoutProductPriceUpdateMixin, schemas.CheckoutConfirmStripe
):
    """Confirm a checkout session using a Stripe confirmation token."""


class CheckoutConfirmRazorpay(
    CheckoutProductPriceUpdateMixin, schemas.CheckoutConfirmRazorpay
):
    """Confirm a checkout session using a completed Razorpay payment."""


def _legacy_checkout_confirm_discriminator(v: Any) -> str:
    if isinstance(v, dict):
        razorpay_payment_id = v.get("razorpay_payment_id")
    else:
        razorpay_payment_id = getattr(v, "razorpay_payment_id", None)
    return "razorpay" if razorpay_payment_id is not None else "stripe"


CheckoutConfirm = Annotated[
    Annotated[CheckoutConfirmStripe, Tag("stripe")]
    | Annotated[CheckoutConfirmRazorpay, Tag("razorpay")],
    Discriminator(_legacy_checkout_confirm_discriminator),
    SetSchemaReference("CheckoutConfirm"),
]
