from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlencode
from uuid import UUID

import stripe as stripe_lib

from repalis.account.repository import AccountRepository
from repalis.account.service import account as account_service
from repalis.config import settings
from repalis.exceptions import BadRequest, ResourceNotFound
from repalis.integrations.repalis.exceptions import (
    RepalisSelfNoActiveSubscription,
    RepalisSelfNotApproved,
    RepalisSelfPaidSubscriptionAlreadyExists,
    RepalisSelfPlanNotFound,
)
from repalis.integrations.repalis.schemas import (
    OrganizationPlan,
    OrganizationPlanFee,
    OrganizationSubscription,
)
from repalis.models import Organization, PlatformPlan
from repalis.organization.repository import OrganizationRepository
from repalis.postgres import AsyncReadSession, AsyncSession

from .repository import PlatformPlanRepository
from .schemas import PlatformPlanCreate, PlatformPlanUpdate


class PlatformPlanNotFound(ResourceNotFound):
    def __init__(self, plan_id: UUID | str) -> None:
        super().__init__(f"Platform plan {plan_id} not found.")


class PlatformPlanValidationError(BadRequest):
    pass


def _ts_to_datetime(timestamp: int | None) -> datetime | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=UTC)


def _standard_fee_tuple() -> tuple[int, int, int]:
    return (
        settings.PLATFORM_FEE_BASIS_POINTS,
        settings.PLATFORM_FEE_FIXED,
        settings.PLATFORM_SUBSCRIPTION_FEE_BASIS_POINTS,
    )


def _early_access_fee_tuple() -> tuple[int, int, int]:
    return (
        settings.PLATFORM_FEE_BASIS_POINTS_EARLY_ACCESS,
        settings.PLATFORM_FEE_FIXED_EARLY_ACCESS,
        settings.PLATFORM_SUBSCRIPTION_FEE_BASIS_POINTS_EARLY_ACCESS,
    )


class PlatformPlanService:
    async def list_admin_plans(
        self,
        session: AsyncReadSession,
        *,
        active_only: bool = False,
        query: str | None = None,
    ) -> Sequence[PlatformPlan]:
        repository = PlatformPlanRepository.from_session(session)
        return await repository.list_plans(active_only=active_only, query=query)

    async def get(self, session: AsyncReadSession, plan_id: UUID) -> PlatformPlan | None:
        repository = PlatformPlanRepository.from_session(session)
        return await repository.get_by_id(plan_id)

    async def get_organization_counts(
        self, session: AsyncReadSession
    ) -> dict[UUID, int]:
        repository = PlatformPlanRepository.from_session(session)
        return await repository.get_organization_counts()

    async def has_managed_plans(self, session: AsyncReadSession) -> bool:
        repository = PlatformPlanRepository.from_session(session)
        return await repository.has_any_plan(active_only=True)

    async def ensure_starter_plan_seeded(
        self, session: AsyncSession
    ) -> PlatformPlan | None:
        """Seed the initial default Free plan on first Backoffice use if table is empty."""
        repository = PlatformPlanRepository.from_session(session)
        if await repository.has_any_plan(active_only=False):
            return None
        plan = PlatformPlan(
            name="Free",
            tier="Free",
            description="Free to start and validate ideas",
            recurring_interval=None,
            price_amount=0,
            price_currency="usd",
            fee_percent=settings.PLATFORM_FEE_BASIS_POINTS,
            fee_fixed=settings.PLATFORM_FEE_FIXED,
            subscription_fee_percent=settings.PLATFORM_SUBSCRIPTION_FEE_BASIS_POINTS,
            features=["All features to sell", "Standard Support"],
            highlight=False,
            is_active=True,
            is_default=True,
            is_custom=False,
            display_order=0,
        )
        created_plan = await repository.create(plan, flush=True)
        if created_plan.is_default:
            await self._sync_organizations_for_plan(
                session,
                created_plan,
                previous_fees=_standard_fee_tuple(),
                bind_unassigned_legacy=True,
            )
        return created_plan

    async def create(
        self, session: AsyncSession, schema: PlatformPlanCreate
    ) -> PlatformPlan:
        repository = PlatformPlanRepository.from_session(session)
        if schema.is_default:
            await repository.clear_default_flags()

        plan = PlatformPlan(
            name=schema.name,
            tier=schema.tier or schema.name,
            description=schema.description,
            recurring_interval=schema.recurring_interval,
            price_amount=schema.price_amount,
            price_currency=schema.price_currency,
            fee_percent=schema.fee_percent,
            fee_fixed=schema.fee_fixed,
            subscription_fee_percent=schema.subscription_fee_percent,
            features=schema.features,
            highlight=schema.highlight,
            is_active=schema.is_active,
            is_default=schema.is_default,
            is_custom=schema.is_custom,
            display_order=schema.display_order,
        )
        created_plan = await repository.create(plan, flush=True)
        if created_plan.is_default:
            await self._sync_organizations_for_plan(
                session,
                created_plan,
                previous_fees=_standard_fee_tuple(),
                bind_unassigned_legacy=True,
            )
        return created_plan

    async def _sync_organizations_for_plan(
        self,
        session: AsyncSession,
        plan: PlatformPlan,
        *,
        previous_fees: tuple[int, int, int],
        bind_unassigned_legacy: bool,
    ) -> int:
        """Sync non-overridden seller accounts to the plan's fee rates."""
        repository = PlatformPlanRepository.from_session(session)
        org_repository = OrganizationRepository.from_session(session)
        early_fees = _early_access_fee_tuple()
        standard_fees = _standard_fee_tuple()
        target_fees = plan.platform_fee_tuple
        synced_count = 0

        orgs = list(await repository.get_organizations_with_account_on_plan(plan.id))
        if bind_unassigned_legacy and plan.is_default:
            unassigned = await repository.get_unassigned_organizations_with_account()
            eligible_legacy_fees = {previous_fees, standard_fees, target_fees}
            for legacy_org in unassigned:
                if (
                    legacy_org.account is not None
                    and not legacy_org.account.platform_fee_overridden
                    and legacy_org.account.platform_fee != early_fees
                    and legacy_org.account.platform_fee in eligible_legacy_fees
                ):
                    await org_repository.update(
                        legacy_org,
                        update_dict={"platform_plan_id": plan.id},
                        flush=True,
                    )
                    orgs.append(legacy_org)

        for org in orgs:
            account = org.account
            if account is None or account.platform_fee_overridden:
                continue
            if account.platform_fee == early_fees and previous_fees != early_fees:
                continue
            if account.platform_fee != target_fees:
                await account_service.set_platform_fee(
                    session,
                    account,
                    fee_percent=plan.fee_percent,
                    fee_fixed=plan.fee_fixed,
                    subscription_fee_percent=plan.subscription_fee_percent,
                )
                synced_count += 1

        if synced_count > 0 or (bind_unassigned_legacy and plan.is_default):
            await session.flush()

        return synced_count

    async def update(
        self,
        session: AsyncSession,
        plan: PlatformPlan,
        schema: PlatformPlanUpdate,
    ) -> tuple[PlatformPlan, int]:
        repository = PlatformPlanRepository.from_session(session)

        if plan.is_default and not schema.is_default:
            raise PlatformPlanValidationError(
                "Mark another $0 plan as Default before unsetting the current default plan."
            )

        if schema.is_default:
            await repository.clear_default_flags(exclude_id=plan.id)

        previous_fees = plan.platform_fee_tuple
        plan = await repository.update(
            plan,
            update_dict={
                "name": schema.name,
                "tier": schema.tier or schema.name,
                "description": schema.description,
                "recurring_interval": schema.recurring_interval,
                "price_amount": schema.price_amount,
                "price_currency": schema.price_currency,
                "fee_percent": schema.fee_percent,
                "fee_fixed": schema.fee_fixed,
                "subscription_fee_percent": schema.subscription_fee_percent,
                "features": schema.features,
                "highlight": schema.highlight,
                "is_active": schema.is_active,
                "is_default": schema.is_default,
                "is_custom": schema.is_custom,
                "display_order": schema.display_order,
            },
            flush=True,
        )

        synced_count = 0
        if schema.sync_existing_fees:
            synced_count = await self._sync_organizations_for_plan(
                session,
                plan,
                previous_fees=previous_fees,
                bind_unassigned_legacy=plan.is_default,
            )

        return plan, synced_count

    async def toggle_active(
        self, session: AsyncSession, plan: PlatformPlan
    ) -> PlatformPlan:
        if plan.is_default and plan.is_active:
            raise PlatformPlanValidationError(
                "Cannot deactivate the current default base plan. Set another $0 plan as Default first."
            )
        repository = PlatformPlanRepository.from_session(session)
        return await repository.update(
            plan, update_dict={"is_active": not plan.is_active}, flush=True
        )

    async def delete(self, session: AsyncSession, plan: PlatformPlan) -> None:
        if plan.is_default:
            raise PlatformPlanValidationError(
                "Cannot delete the default base plan. Assign another $0 plan as Default first."
            )
        repository = PlatformPlanRepository.from_session(session)
        assigned_count = await repository.count_organizations_on_plan(plan.id)
        if assigned_count > 0:
            raise PlatformPlanValidationError(
                f"Cannot delete this plan while {assigned_count} organization(s) are assigned to it. "
                "Deactivate it or reassign those organizations first."
            )
        await repository.soft_delete(plan)

    async def assign_plan(
        self,
        session: AsyncSession,
        organization: Organization,
        plan: PlatformPlan | None,
        *,
        clear_stripe_state: bool = True,
    ) -> Organization:
        plan_repository = PlatformPlanRepository.from_session(session)
        account = await AccountRepository.from_session(session).get_by_organization(
            organization.id
        )

        target_plan = plan
        if target_plan is None:
            target_plan = await plan_repository.get_default_plan()

        update_dict: dict[str, Any] = {
            "platform_plan_id": target_plan.id if target_plan is not None else None,
        }
        if clear_stripe_state:
            update_dict.update(
                {
                    "platform_plan_subscription_id": None,
                    "platform_plan_subscription_status": None,
                    "platform_plan_cancel_at_period_end": False,
                    "platform_plan_started_at": None,
                    "platform_plan_current_period_start": None,
                    "platform_plan_current_period_end": None,
                    "platform_plan_canceled_at": None,
                }
            )

        org_repository = OrganizationRepository.from_session(session)
        organization = await org_repository.update(
            organization, update_dict=update_dict, flush=True
        )

        if account is not None:
            if target_plan is not None:
                fee_percent, fee_fixed, sub_fee_percent = target_plan.platform_fee_tuple
            else:
                fee_percent, fee_fixed, sub_fee_percent = _standard_fee_tuple()
            await account_service.set_platform_fee(
                session,
                account,
                fee_percent=fee_percent,
                fee_fixed=fee_fixed,
                subscription_fee_percent=sub_fee_percent,
            )
            await AccountRepository.from_session(session).update(
                account, update_dict={"platform_fee_overridden": False}
            )
            await session.flush()

        return organization

    async def apply_default_plan_on_create(
        self, session: AsyncSession, organization: Organization
    ) -> None:
        """Bind a newly created organization to the active default plan if configured."""
        default_plan = await PlatformPlanRepository.from_session(
            session
        ).get_default_plan()
        if default_plan is None:
            return
        await self.assign_plan(session, organization, default_plan)

    async def _resolve_current_plan(
        self, session: AsyncReadSession, organization: Organization
    ) -> tuple[OrganizationPlan, PlatformPlan | None]:
        plan_repository = PlatformPlanRepository.from_session(session)
        account = await AccountRepository.from_session(session).get_by_organization(
            organization.id
        )

        assigned_plan: PlatformPlan | None = None
        if organization.platform_plan_id is not None:
            assigned_plan = await plan_repository.get_by_id(
                organization.platform_plan_id
            )

        if account is not None and account.platform_fee_overridden:
            bps, fixed, _ = account.platform_fee
            return (
                OrganizationPlan.custom_plan(
                    fee_percent=bps,
                    fee_fixed=fixed,
                    currency=(
                        assigned_plan.price_currency
                        if assigned_plan is not None
                        else "usd"
                    ),
                ),
                assigned_plan,
            )

        if assigned_plan is not None:
            resolved = OrganizationPlan.from_platform_plan(assigned_plan)
            if (
                account is not None
                and account.platform_fee != assigned_plan.platform_fee_tuple
            ):
                bps, fixed, _ = account.platform_fee
                resolved = resolved.model_copy(
                    update={
                        "transaction_fee": OrganizationPlanFee(
                            percent=bps, fixed=fixed
                        )
                    }
                )
            return resolved, assigned_plan

        default_plan = await plan_repository.get_default_plan()
        if account is not None:
            if (
                default_plan is not None
                and account.platform_fee == default_plan.platform_fee_tuple
            ):
                return OrganizationPlan.from_platform_plan(default_plan), default_plan
            if account.platform_fee == _early_access_fee_tuple():
                return (
                    OrganizationPlan.early_member(
                        fee_percent=settings.PLATFORM_FEE_BASIS_POINTS_EARLY_ACCESS,
                        fee_fixed=settings.PLATFORM_FEE_FIXED_EARLY_ACCESS,
                    ),
                    None,
                )
            if account.platform_fee != _standard_fee_tuple():
                bps, fixed, _ = account.platform_fee
                return (
                    OrganizationPlan.custom_plan(fee_percent=bps, fee_fixed=fixed),
                    None,
                )

        if default_plan is not None:
            return OrganizationPlan.from_platform_plan(default_plan), default_plan

        return (
            OrganizationPlan.free(
                fee_percent=settings.PLATFORM_FEE_BASIS_POINTS,
                fee_fixed=settings.PLATFORM_FEE_FIXED,
            ),
            None,
        )

    async def list_plans_for_organization(
        self, session: AsyncReadSession, organization: Organization
    ) -> list[OrganizationPlan]:
        repository = PlatformPlanRepository.from_session(session)
        public_plans = await repository.list_plans(
            active_only=True, include_custom=False
        )
        current_plan, matched_db_plan = await self._resolve_current_plan(
            session, organization
        )

        plans: list[OrganizationPlan] = []
        has_default_in_db = any(p.is_default for p in public_plans)

        if not has_default_in_db:
            if matched_db_plan is None:
                plans.append(current_plan)
            else:
                plans.append(
                    OrganizationPlan.free(
                        fee_percent=settings.PLATFORM_FEE_BASIS_POINTS,
                        fee_fixed=settings.PLATFORM_FEE_FIXED,
                    )
                )

        seen_ids: set[str] = set()
        for db_plan in public_plans:
            plan_schema = OrganizationPlan.from_platform_plan(db_plan)
            if plan_schema.product_id is not None:
                seen_ids.add(plan_schema.product_id)
            plans.append(plan_schema)

        if (
            matched_db_plan is not None
            and str(matched_db_plan.id) not in seen_ids
            and not current_plan.custom
        ):
            plans.append(current_plan)

        return plans

    async def get_subscription_for_organization(
        self, session: AsyncReadSession, organization: Organization
    ) -> OrganizationSubscription:
        current_plan, matched_db_plan = await self._resolve_current_plan(
            session, organization
        )

        if (
            organization.platform_plan_subscription_id is not None
            and matched_db_plan is not None
        ):
            return OrganizationSubscription.from_platform_plan(
                plan=current_plan,
                subscription_id=organization.platform_plan_subscription_id,
                status=organization.platform_plan_subscription_status or "active",
                amount=matched_db_plan.price_amount,
                currency=matched_db_plan.price_currency,
                recurring_interval=matched_db_plan.recurring_interval,
                cancel_at_period_end=organization.platform_plan_cancel_at_period_end,
                started_at=organization.platform_plan_started_at,
                current_period_start=organization.platform_plan_current_period_start,
                current_period_end=organization.platform_plan_current_period_end,
                canceled_at=organization.platform_plan_canceled_at,
            )

        return OrganizationSubscription.free(plan=current_plan)

    async def _require_stripe_key(self) -> None:
        if not settings.STRIPE_SECRET_KEY:
            raise PlatformPlanValidationError(
                "Stripe is not configured on the platform to process paid plan checkouts."
            )
        stripe_lib.api_key = settings.STRIPE_SECRET_KEY

    async def start_paid_checkout(
        self,
        session: AsyncSession,
        organization: Organization,
        *,
        product_id: str,
        complete_endpoint_url: str,
        success_url: str | None = None,
        return_url: str | None = None,
    ) -> tuple[str, str, datetime]:
        if not organization.can_change_plan():
            raise RepalisSelfNotApproved(organization.id)

        try:
            plan_uuid = UUID(product_id)
        except ValueError as e:
            raise RepalisSelfPlanNotFound(product_id) from e

        plan_repository = PlatformPlanRepository.from_session(session)
        plan = await plan_repository.get_by_id(plan_uuid)
        if plan is None or not plan.is_active or plan.is_custom:
            raise RepalisSelfPlanNotFound(product_id)

        if plan.price_amount <= 0 or plan.recurring_interval not in ("month", "year"):
            raise PlatformPlanValidationError(
                "Selected plan is free and can be activated without checkout."
            )

        if organization.platform_plan_subscription_id is not None:
            raise RepalisSelfPaidSubscriptionAlreadyExists(organization.id)

        await self._require_stripe_key()

        customer_id = organization.platform_plan_stripe_customer_id
        if customer_id is None:
            customer_metadata = {"repalis_organization_id": str(organization.id)}
            if organization.email:
                customer = await stripe_lib.Customer.create_async(
                    name=organization.name,
                    email=organization.email,
                    metadata=customer_metadata,
                )
            else:
                customer = await stripe_lib.Customer.create_async(
                    name=organization.name,
                    metadata=customer_metadata,
                )
            customer_id = customer.id
            await OrganizationRepository.from_session(session).update(
                organization,
                update_dict={"platform_plan_stripe_customer_id": customer_id},
            )

        next_url = (
            success_url
            or f"{settings.FRONTEND_BASE_URL}/dashboard/{organization.slug}/settings/billing?checkout_success=true"
        )
        separator = "&" if "?" in complete_endpoint_url else "?"
        stripe_success_url = (
            f"{complete_endpoint_url}{separator}"
            f"{urlencode({'next': next_url})}&session_id={{CHECKOUT_SESSION_ID}}"
        )
        stripe_cancel_url = (
            return_url
            or f"{settings.FRONTEND_BASE_URL}/dashboard/{organization.slug}/settings/billing/change-plan"
        )

        recurring_interval: Literal["month", "year"] = (
            "year" if plan.recurring_interval == "year" else "month"
        )

        checkout_session = await stripe_lib.checkout.Session.create_async(
            mode="subscription",
            customer=customer_id,
            line_items=[
                {
                    "price_data": {
                        "currency": plan.price_currency,
                        "unit_amount": plan.price_amount,
                        "recurring": {"interval": recurring_interval},
                        "product_data": (
                            {
                                "name": f"Repalis {plan.name}",
                                "description": plan.description,
                            }
                            if plan.description
                            else {"name": f"Repalis {plan.name}"}
                        ),
                    },
                    "quantity": 1,
                }
            ],
            metadata={
                "repalis_organization_id": str(organization.id),
                "repalis_platform_plan_id": str(plan.id),
            },
            subscription_data={
                "metadata": {
                    "repalis_organization_id": str(organization.id),
                    "repalis_platform_plan_id": str(plan.id),
                }
            },
            success_url=stripe_success_url,
            cancel_url=stripe_cancel_url,
        )
        if not checkout_session.url:
            raise PlatformPlanValidationError("Stripe did not return a checkout URL.")
        expires_at = _ts_to_datetime(
            getattr(checkout_session, "expires_at", None)
        ) or (datetime.now(UTC) + timedelta(hours=24))
        return checkout_session.id, checkout_session.url, expires_at

    async def complete_paid_checkout(
        self,
        session: AsyncSession,
        organization: Organization,
        *,
        checkout_session_id: str,
    ) -> Organization:
        await self._require_stripe_key()
        checkout_session = await stripe_lib.checkout.Session.retrieve_async(
            checkout_session_id,
            expand=["subscription"],
        )
        metadata = checkout_session.metadata or {}
        if metadata.get("repalis_organization_id") != str(organization.id):
            raise PlatformPlanValidationError(
                "Checkout session does not belong to this organization."
            )
        plan_id_raw = metadata.get("repalis_platform_plan_id")
        if not plan_id_raw:
            raise PlatformPlanValidationError(
                "Checkout session is missing platform plan metadata."
            )
        if checkout_session.payment_status not in ("paid", "no_payment_required"):
            return organization

        return await self.activate_stripe_subscription(
            session,
            organization,
            plan_id=UUID(plan_id_raw),
            stripe_subscription=checkout_session.subscription,
            stripe_customer_id=str(checkout_session.customer)
            if checkout_session.customer
            else None,
        )

    async def activate_stripe_subscription(
        self,
        session: AsyncSession,
        organization: Organization,
        *,
        plan_id: UUID,
        stripe_subscription: Any,
        stripe_customer_id: str | None = None,
    ) -> Organization:
        plan = await PlatformPlanRepository.from_session(session).get_by_id(plan_id)
        if plan is None:
            raise PlatformPlanNotFound(plan_id)

        if isinstance(stripe_subscription, str):
            await self._require_stripe_key()
            stripe_subscription = await stripe_lib.Subscription.retrieve_async(
                stripe_subscription
            )

        sub_id = (
            getattr(stripe_subscription, "id", None) if stripe_subscription else None
        )
        status = (
            getattr(stripe_subscription, "status", None)
            if stripe_subscription
            else "active"
        )
        cancel_at_period_end = bool(
            getattr(stripe_subscription, "cancel_at_period_end", False)
            if stripe_subscription
            else False
        )
        started_ts = (
            getattr(stripe_subscription, "start_date", None)
            or getattr(stripe_subscription, "created", None)
            if stripe_subscription
            else None
        )
        period_start_ts = None
        period_end_ts = None
        if stripe_subscription is not None:
            items = getattr(stripe_subscription, "items", None)
            item_list = getattr(items, "data", None) if items else None
            if item_list:
                period_start_ts = getattr(item_list[0], "current_period_start", None)
                period_end_ts = getattr(item_list[0], "current_period_end", None)
            if period_start_ts is None:
                period_start_ts = getattr(
                    stripe_subscription, "current_period_start", None
                )
            if period_end_ts is None:
                period_end_ts = getattr(stripe_subscription, "current_period_end", None)

        canceled_ts = (
            getattr(stripe_subscription, "canceled_at", None)
            if stripe_subscription
            else None
        )

        update_dict: dict[str, Any] = {
            "platform_plan_id": plan.id,
            "platform_plan_subscription_id": sub_id,
            "platform_plan_subscription_status": status,
            "platform_plan_cancel_at_period_end": cancel_at_period_end,
            "platform_plan_started_at": _ts_to_datetime(started_ts)
            or organization.platform_plan_started_at
            or datetime.now(UTC),
            "platform_plan_current_period_start": _ts_to_datetime(period_start_ts),
            "platform_plan_current_period_end": _ts_to_datetime(period_end_ts),
            "platform_plan_canceled_at": _ts_to_datetime(canceled_ts),
        }
        if stripe_customer_id:
            update_dict["platform_plan_stripe_customer_id"] = stripe_customer_id

        organization = await OrganizationRepository.from_session(session).update(
            organization, update_dict=update_dict, flush=True
        )

        account = await AccountRepository.from_session(session).get_by_organization(
            organization.id
        )
        if account is not None:
            await account_service.set_platform_fee(
                session,
                account,
                fee_percent=plan.fee_percent,
                fee_fixed=plan.fee_fixed,
                subscription_fee_percent=plan.subscription_fee_percent,
            )
            await AccountRepository.from_session(session).update(
                account, update_dict={"platform_fee_overridden": False}
            )
            await session.flush()

        return organization

    async def switch_plan(
        self,
        session: AsyncSession,
        organization: Organization,
        *,
        product_id: str,
    ) -> OrganizationSubscription:
        try:
            plan_uuid = UUID(product_id)
        except ValueError as e:
            raise RepalisSelfPlanNotFound(product_id) from e

        plan = await PlatformPlanRepository.from_session(session).get_by_id(plan_uuid)
        if plan is None or not plan.is_active or plan.is_custom:
            raise RepalisSelfPlanNotFound(product_id)

        if organization.platform_plan_subscription_id is None:
            if plan.price_amount > 0:
                if not organization.can_change_plan():
                    raise RepalisSelfNotApproved(organization.id)
                raise PlatformPlanValidationError(
                    "Paid plans require completing checkout first."
                )
            organization = await self.assign_plan(session, organization, plan)
            return await self.get_subscription_for_organization(session, organization)

        if not organization.can_change_plan():
            raise RepalisSelfNotApproved(organization.id)

        if plan.price_amount == 0:
            return await self.cancel_subscription(session, organization)

        await self._require_stripe_key()
        stripe_sub = await stripe_lib.Subscription.retrieve_async(
            organization.platform_plan_subscription_id
        )
        current_items = stripe_sub["items"]["data"]
        if not current_items:
            raise RepalisSelfNoActiveSubscription(organization.id)

        current_item = current_items[0]
        stripe_product_id = current_item["price"]["product"]
        old_amount = (
            current_item["price"]["unit_amount"]
            if current_item["price"].get("unit_amount") is not None
            else 0
        )
        proration_behavior: Literal["create_prorations", "none"] = (
            "create_prorations" if plan.price_amount > old_amount else "none"
        )
        recurring_interval: Literal["month", "year"] = (
            "year" if plan.recurring_interval == "year" else "month"
        )

        updated_sub = await stripe_lib.Subscription.modify_async(
            organization.platform_plan_subscription_id,
            cancel_at_period_end=False,
            proration_behavior=proration_behavior,
            items=[
                {
                    "id": current_item["id"],
                    "price_data": {
                        "currency": plan.price_currency,
                        "product": stripe_product_id,
                        "unit_amount": plan.price_amount,
                        "recurring": {"interval": recurring_interval},
                    },
                }
            ],
            metadata={
                "repalis_organization_id": str(organization.id),
                "repalis_platform_plan_id": str(plan.id),
            },
        )
        organization = await self.activate_stripe_subscription(
            session,
            organization,
            plan_id=plan.id,
            stripe_subscription=updated_sub,
        )
        return await self.get_subscription_for_organization(session, organization)

    async def cancel_subscription(
        self,
        session: AsyncSession,
        organization: Organization,
    ) -> OrganizationSubscription:
        if organization.platform_plan_subscription_id is not None:
            await self._require_stripe_key()
            updated_sub = await stripe_lib.Subscription.modify_async(
                organization.platform_plan_subscription_id,
                cancel_at_period_end=True,
            )
            organization = await OrganizationRepository.from_session(session).update(
                organization,
                update_dict={
                    "platform_plan_cancel_at_period_end": True,
                    "platform_plan_canceled_at": _ts_to_datetime(
                        getattr(updated_sub, "canceled_at", None)
                    )
                    or datetime.now(UTC),
                },
                flush=True,
            )
            return await self.get_subscription_for_organization(session, organization)

        default_plan = await PlatformPlanRepository.from_session(
            session
        ).get_default_plan()
        organization = await self.assign_plan(session, organization, default_plan)
        return await self.get_subscription_for_organization(session, organization)

    async def handle_stripe_subscription_deleted(
        self, session: AsyncSession, stripe_subscription: stripe_lib.Subscription
    ) -> None:
        metadata = getattr(stripe_subscription, "metadata", None) or {}
        org_id_raw = metadata.get("repalis_organization_id")
        if not org_id_raw:
            return
        try:
            org_id = UUID(org_id_raw)
        except ValueError:
            return

        organization = await OrganizationRepository.from_session(session).get_by_id(
            org_id
        )
        if (
            organization is None
            or organization.platform_plan_subscription_id != stripe_subscription.id
        ):
            return

        default_plan = await PlatformPlanRepository.from_session(
            session
        ).get_default_plan()
        await self.assign_plan(session, organization, default_plan)


platform_plan = PlatformPlanService()
