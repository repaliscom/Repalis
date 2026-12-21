from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import joinedload

from repalis.kit.repository import (
    Options,
    RepositoryBase,
    RepositorySoftDeletionIDMixin,
    RepositorySoftDeletionMixin,
)
from repalis.models import Organization, PlatformPlan


class PlatformPlanRepository(
    RepositorySoftDeletionIDMixin[PlatformPlan, UUID],
    RepositorySoftDeletionMixin[PlatformPlan],
    RepositoryBase[PlatformPlan],
):
    model = PlatformPlan

    async def list_plans(
        self,
        *,
        active_only: bool = False,
        include_custom: bool = True,
        query: str | None = None,
    ) -> Sequence[PlatformPlan]:
        statement = self.get_base_statement()
        if active_only:
            statement = statement.where(PlatformPlan.is_active.is_(True))
        if not include_custom:
            statement = statement.where(PlatformPlan.is_custom.is_(False))
        if query:
            pattern = f"%{query.strip()}%"
            statement = statement.where(
                or_(
                    PlatformPlan.name.ilike(pattern),
                    PlatformPlan.tier.ilike(pattern),
                    PlatformPlan.description.ilike(pattern),
                )
            )
        statement = statement.order_by(
            PlatformPlan.display_order.asc(),
            PlatformPlan.created_at.asc(),
        )
        return await self.get_all(statement)

    async def get_default_plan(
        self, *, options: Options = ()
    ) -> PlatformPlan | None:
        statement = (
            self.get_base_statement()
            .where(
                PlatformPlan.is_default.is_(True),
                PlatformPlan.is_active.is_(True),
            )
            .options(*options)
        )
        return await self.get_one_or_none(statement)

    async def has_any_plan(self, *, active_only: bool = True) -> bool:
        statement = self.get_base_statement().with_only_columns(PlatformPlan.id)
        if active_only:
            statement = statement.where(PlatformPlan.is_active.is_(True))
        statement = statement.limit(1)
        result = await self.session.execute(statement)
        return result.scalar_one_or_none() is not None

    async def clear_default_flags(self, *, exclude_id: UUID | None = None) -> None:
        statement = (
            update(PlatformPlan)
            .where(
                PlatformPlan.is_default.is_(True),
                PlatformPlan.deleted_at.is_(None),
            )
            .values(is_default=False)
        )
        if exclude_id is not None:
            statement = statement.where(PlatformPlan.id != exclude_id)
        await self.session.execute(statement)

    async def get_organization_counts(self) -> dict[UUID, int]:
        statement = (
            select(Organization.platform_plan_id, func.count(Organization.id))
            .where(
                Organization.platform_plan_id.is_not(None),
                Organization.deleted_at.is_(None),
            )
            .group_by(Organization.platform_plan_id)
        )
        result = await self.session.execute(statement)
        return {
            plan_id: count
            for plan_id, count in result.all()
            if plan_id is not None
        }

    async def count_organizations_on_plan(self, plan_id: UUID) -> int:
        statement = (
            select(func.count(Organization.id))
            .where(
                Organization.platform_plan_id == plan_id,
                Organization.deleted_at.is_(None),
            )
        )
        result = await self.session.execute(statement)
        return int(result.scalar_one() or 0)

    async def get_organizations_with_account_on_plan(
        self, plan_id: UUID
    ) -> Sequence[Organization]:
        statement = (
            select(Organization)
            .where(
                Organization.platform_plan_id == plan_id,
                Organization.deleted_at.is_(None),
            )
            .options(joinedload(Organization.account))
        )
        result = await self.session.execute(statement)
        return result.scalars().unique().all()

    async def get_unassigned_organizations_with_account(self) -> Sequence[Organization]:
        statement = (
            select(Organization)
            .where(
                Organization.platform_plan_id.is_(None),
                Organization.deleted_at.is_(None),
            )
            .options(joinedload(Organization.account))
        )
        result = await self.session.execute(statement)
        return result.scalars().unique().all()
