from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from repalis.account.service import account as account_service
from repalis.models.user import User
from repalis.platform_plan.schemas import PlatformPlanCreate
from repalis.platform_plan.service import platform_plan as platform_plan_service
from repalis.postgres import AsyncSession
from tests.fixtures.database import SaveFixture
from tests.fixtures.random_objects import create_account, create_organization


@pytest.mark.anyio
class TestPlatformPlanService:
    async def test_list_and_switch_free_plans_preserves_custom_override(
        self,
        session: AsyncSession,
        save_fixture: SaveFixture,
        user: User,
    ) -> None:
        starter = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Starter Free",
                fee_percent=500,
                fee_fixed=50,
                is_default=True,
                display_order=1,
            ),
        )
        promo = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Indie Promo",
                fee_percent=350,
                fee_fixed=35,
                display_order=2,
            ),
        )
        hidden_vip = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Secret VIP",
                fee_percent=100,
                fee_fixed=10,
                is_custom=True,
                display_order=3,
            ),
        )

        acct = await create_account(save_fixture, user)
        org = await create_organization(
            save_fixture, account=acct, name_prefix="switch-org"
        )

        plans = await platform_plan_service.list_plans_for_organization(session, org)
        assert [p.name for p in plans] == ["Starter Free", "Indie Promo"]
        assert hidden_vip.name not in [p.name for p in plans]

        # Switching to Indie Promo updates org + account fee
        sub = await platform_plan_service.switch_plan(
            session, org, product_id=str(promo.id)
        )
        await session.refresh(acct)
        assert sub.plan.name == "Indie Promo"
        assert acct.platform_fee == (350, 35, 0)

        # Manual Edit Fees override makes org show Custom
        await account_service.set_platform_fee(
            session,
            acct,
            fee_percent=200,
            fee_fixed=0,
            subscription_fee_percent=0,
        )
        acct.platform_fee_overridden = True
        session.add(acct)
        await session.flush()
        sub_after_override = await platform_plan_service.get_subscription_for_organization(
            session, org
        )
        assert sub_after_override.plan.name == "Custom"
        assert sub_after_override.plan.custom is True
        assert sub_after_override.plan.transaction_fee is not None
        assert sub_after_override.plan.transaction_fee.percent == 200
        assert starter.id != promo.id

    async def test_legacy_unassigned_org_and_default_plan_updates_visible_to_all(
        self,
        session: AsyncSession,
        save_fixture: SaveFixture,
        user: User,
    ) -> None:
        from repalis.platform_plan.schemas import PlatformPlanUpdate

        old_acct = await create_account(save_fixture, user)
        old_org = await create_organization(
            save_fixture, account=old_acct, name_prefix="old-org"
        )

        free_plan = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Free",
                fee_percent=500,
                fee_fixed=50,
                is_default=True,
                display_order=0,
            ),
        )
        grow_plan = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Grow",
                tier="Grow",
                recurring_interval="month",
                price_amount=500,
                fee_percent=300,
                fee_fixed=30,
                display_order=1,
            ),
        )

        # Old user gets updated when Free plan updates 5% -> 8%
        await platform_plan_service.update(
            session,
            free_plan,
            PlatformPlanUpdate(
                name="Free",
                fee_percent=800,
                fee_fixed=50,
                subscription_fee_percent=0,
                is_active=True,
                is_default=True,
                sync_existing_fees=True,
            ),
        )
        await session.refresh(old_org)
        await session.refresh(old_acct)
        assert old_org.platform_plan_id == free_plan.id
        assert old_acct.platform_fee == (800, 50, 0)

        # Old user sees Free (8%) AND newly created Grow plan (not mistakenly locked as Custom)
        old_sub = await platform_plan_service.get_subscription_for_organization(
            session, old_org
        )
        assert old_sub.plan.name == "Free"
        assert old_sub.plan.custom is False
        assert old_sub.plan.transaction_fee is not None
        assert old_sub.plan.transaction_fee.percent == 800

        visible_plans = await platform_plan_service.list_plans_for_organization(
            session, old_org
        )
        assert [p.name for p in visible_plans] == ["Free", grow_plan.name]

    async def test_paid_checkout_and_cancellation_flow(
        self,
        session: AsyncSession,
        save_fixture: SaveFixture,
        user: User,
        mocker: MockerFixture,
    ) -> None:
        await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Free",
                fee_percent=500,
                fee_fixed=50,
                is_default=True,
                display_order=1,
            ),
        )
        pro = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="Pro",
                tier="Pro",
                recurring_interval="month",
                price_amount=2900,
                fee_percent=300,
                fee_fixed=30,
                display_order=2,
            ),
        )

        acct = await create_account(save_fixture, user)
        org = await create_organization(
            save_fixture, account=acct, name_prefix="paid-org"
        )

        mocker.patch(
            "repalis.platform_plan.service.settings.STRIPE_SECRET_KEY", "sk_test_123"
        )
        mocker.patch(
            "repalis.integrations.stripe.service.stripe_lib.Customer.create_async",
            AsyncMock(return_value=SimpleNamespace(id="cus_test_1")),
        )
        mocker.patch(
            "repalis.integrations.stripe.service.stripe_lib.checkout.Session.create_async",
            AsyncMock(
                return_value=SimpleNamespace(
                    id="cs_test_1",
                    url="https://checkout.stripe.com/pay/cs_test_1",
                    expires_at=1700086400,
                )
            ),
        )

        checkout_id, checkout_url, _expires_at = (
            await platform_plan_service.start_paid_checkout(
                session,
                org,
                product_id=str(pro.id),
                complete_endpoint_url=f"http://127.0.0.1:8000/v1/organizations/{org.id}/subscription/complete",
            )
        )
        assert checkout_id == "cs_test_1"
        assert "checkout.stripe.com" in checkout_url

        fake_sub = SimpleNamespace(
            id="sub_test_1",
            status="active",
            cancel_at_period_end=False,
            start_date=1700000000,
            canceled_at=None,
            items=SimpleNamespace(
                data=[
                    SimpleNamespace(
                        current_period_start=1700000000,
                        current_period_end=1702592000,
                    )
                ]
            ),
            metadata={
                "repalis_organization_id": str(org.id),
                "repalis_platform_plan_id": str(pro.id),
            },
        )
        mocker.patch(
            "repalis.integrations.stripe.service.stripe_lib.checkout.Session.retrieve_async",
            AsyncMock(
                return_value=SimpleNamespace(
                    id="cs_test_1",
                    payment_status="paid",
                    customer="cus_test_1",
                    subscription=fake_sub,
                    metadata={
                        "repalis_organization_id": str(org.id),
                        "repalis_platform_plan_id": str(pro.id),
                    },
                )
            ),
        )

        await platform_plan_service.complete_paid_checkout(
            session, org, checkout_session_id="cs_test_1"
        )
        await session.refresh(org)
        await session.refresh(acct)
        assert org.platform_plan_id == pro.id
        assert org.platform_plan_subscription_id == "sub_test_1"
        assert acct.platform_fee == (300, 30, 0)

        # Cancel schedules period-end cancellation
        mocker.patch(
            "repalis.integrations.stripe.service.stripe_lib.Subscription.modify_async",
            AsyncMock(return_value=SimpleNamespace(canceled_at=1701000000)),
        )
        canceled_sub = await platform_plan_service.cancel_subscription(session, org)
        assert canceled_sub.cancel_at_period_end is True

        # Webhook customer.subscription.deleted reverts to default Free plan
        await platform_plan_service.handle_stripe_subscription_deleted(
            session, fake_sub  # type: ignore[arg-type]
        )
        await session.refresh(org)
        await session.refresh(acct)
        assert org.platform_plan_subscription_id is None
        assert acct.platform_fee == (500, 50, 0)
