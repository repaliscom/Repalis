from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, update

from repalis.enums import PaymentProcessor
from repalis.kit.repository import (
    Options,
    RepositoryBase,
    RepositorySoftDeletionIDMixin,
    RepositorySoftDeletionMixin,
)
from repalis.models import PaymentGateway


class PaymentGatewayRepository(
    RepositorySoftDeletionIDMixin[PaymentGateway, UUID],
    RepositorySoftDeletionMixin[PaymentGateway],
    RepositoryBase[PaymentGateway],
):
    model = PaymentGateway

    async def list_gateways(
        self,
        *,
        enabled_only: bool = False,
        options: Options = (),
    ) -> Sequence[PaymentGateway]:
        statement = self.get_base_statement().options(*options)
        if enabled_only:
            statement = statement.where(PaymentGateway.is_enabled.is_(True))
        statement = statement.order_by(
            PaymentGateway.display_order.asc(),
            PaymentGateway.created_at.asc(),
        )
        return await self.get_all(statement)

    async def get_by_processor(
        self,
        processor: PaymentProcessor,
        *,
        options: Options = (),
    ) -> PaymentGateway | None:
        statement = (
            self.get_base_statement()
            .where(PaymentGateway.processor == processor)
            .options(*options)
        )
        return await self.get_one_or_none(statement)

    async def get_default_enabled(
        self, *, options: Options = ()
    ) -> PaymentGateway | None:
        statement = (
            self.get_base_statement()
            .where(
                PaymentGateway.is_enabled.is_(True),
                PaymentGateway.is_default.is_(True),
            )
            .options(*options)
        )
        return await self.get_one_or_none(statement)

    async def clear_default(self, *, exclude_id: UUID | None = None) -> None:
        statement = (
            update(PaymentGateway)
            .where(
                PaymentGateway.deleted_at.is_(None),
                PaymentGateway.is_default.is_(True),
            )
            .values(is_default=False)
        )
        if exclude_id is not None:
            statement = statement.where(PaymentGateway.id != exclude_id)
        await self.session.execute(statement)

    async def has_any(self) -> bool:
        statement = (
            select(PaymentGateway.id)
            .where(PaymentGateway.deleted_at.is_(None))
            .limit(1)
        )
        return (await self.session.scalar(statement)) is not None
