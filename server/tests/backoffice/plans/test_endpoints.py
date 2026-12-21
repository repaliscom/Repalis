from collections.abc import AsyncGenerator

import httpx2
import pytest

from repalis.account.service import account as account_service
from repalis.backoffice.app import app as backoffice_app
from repalis.backoffice.dependencies import get_admin
from repalis.models.backoffice_user_session import BackofficeUserSession
from repalis.models.user import User
from repalis.platform_plan.schemas import PlatformPlanCreate
from repalis.platform_plan.service import platform_plan as platform_plan_service
from repalis.postgres import AsyncSession, get_db_session
from tests.fixtures.database import SaveFixture
from tests.fixtures.random_objects import create_account, create_organization


@pytest.fixture
async def backoffice_client(
    session: AsyncSession, backoffice_user_session: BackofficeUserSession
) -> AsyncGenerator[httpx2.AsyncClient]:
    backoffice_app.dependency_overrides[get_db_session] = lambda: session
    backoffice_app.dependency_overrides[get_admin] = lambda: backoffice_user_session
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=backoffice_app),
            base_url="http://test",
        ) as client:
            yield client
    finally:
        backoffice_app.dependency_overrides.pop(get_db_session, None)
        backoffice_app.dependency_overrides.pop(get_admin, None)


@pytest.mark.anyio
class TestBackofficePlans:
    async def test_list_seeds_starter_plan_and_renders(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
    ) -> None:
        response = await backoffice_client.get("/plans/")
        assert response.status_code == 200
        assert "Platform Plans" in response.text
        assert "Create Plan" in response.text
        assert "Free" in response.text

        plans = await platform_plan_service.list_admin_plans(session)
        assert len(plans) == 1
        assert plans[0].is_default is True

    async def test_create_edit_sync_and_guards(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
        save_fixture: SaveFixture,
        user: User,
    ) -> None:
        create_resp = await backoffice_client.post(
            "/plans/new",
            data={
                "name": "Pro",
                "tier": "Pro",
                "description": "For scaling sellers",
                "recurring_interval": "month",
                "price_amount": "29.00",
                "fee_percent": "3.00",
                "fee_fixed": "0.30",
                "subscription_fee_percent": "0.00",
                "features": "Priority Support\nCustom Domains",
                "display_order": "10",
                "is_active": "on",
                "highlight": "on",
            },
        )
        assert create_resp.status_code == 307
        assert create_resp.headers.get("location") == "http://test/plans/"

        plans = await platform_plan_service.list_admin_plans(session)
        pro = next(p for p in plans if p.name == "Pro")
        assert pro.price_amount == 2900
        assert pro.fee_percent == 300
        assert pro.fee_fixed == 30
        assert pro.highlight is True

        acct_synced = await create_account(save_fixture, user)
        org_synced = await create_organization(
            save_fixture, account=acct_synced, name_prefix="synced-org"
        )
        await platform_plan_service.assign_plan(session, org_synced, pro)

        acct_custom = await create_account(save_fixture, user)
        org_custom = await create_organization(
            save_fixture, account=acct_custom, name_prefix="custom-org"
        )
        await platform_plan_service.assign_plan(session, org_custom, pro)
        await account_service.set_platform_fee(
            session,
            acct_custom,
            fee_percent=150,
            fee_fixed=10,
            subscription_fee_percent=0,
        )
        acct_custom.platform_fee_overridden = True
        session.add(acct_custom)
        await session.flush()

        # Edit Pro fees WITH sync_existing_fees checked
        edit_resp = await backoffice_client.post(
            f"/plans/{pro.id}/edit",
            data={
                "name": "Pro",
                "tier": "Pro",
                "description": "Updated Pro",
                "recurring_interval": "month",
                "price_amount": "39.00",
                "fee_percent": "2.50",
                "fee_fixed": "0.25",
                "subscription_fee_percent": "0.00",
                "features": "Priority Support",
                "display_order": "10",
                "is_active": "on",
                "sync_existing_fees": "on",
            },
        )
        assert edit_resp.status_code == 307
        assert edit_resp.headers.get("location") == "http://test/plans/"

        await session.refresh(acct_synced)
        await session.refresh(acct_custom)
        assert acct_synced.platform_fee == (250, 25, 0)
        # Custom override must remain intact
        assert acct_custom.platform_fee == (150, 10, 0)

        # Deleting a plan with assigned sellers is blocked cleanly
        del_blocked = await backoffice_client.post(f"/plans/{pro.id}/delete")
        assert del_blocked.status_code == 200
        assert del_blocked.headers.get("HX-Redirect") is None

    async def test_assign_plan_endpoint_on_organization(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
        save_fixture: SaveFixture,
        user: User,
    ) -> None:
        acct = await create_account(save_fixture, user)
        org = await create_organization(
            save_fixture, account=acct, name_prefix="assign-org"
        )

        vip = await platform_plan_service.create(
            session,
            PlatformPlanCreate(
                name="VIP Free",
                fee_percent=200,
                fee_fixed=20,
                is_custom=True,
            ),
        )

        get_modal = await backoffice_client.get(
            f"/organizations/{org.id}/assign-plan"
        )
        assert get_modal.status_code == 200
        assert "VIP Free" in get_modal.text

        post_resp = await backoffice_client.post(
            f"/organizations/{org.id}/assign-plan",
            data={"plan_id": str(vip.id)},
        )
        assert post_resp.status_code == 307
        assert (
            post_resp.headers.get("location")
            == f"http://test/organizations/{org.id}?section=account"
        )

        await session.refresh(org)
        await session.refresh(acct)
        assert org.platform_plan_id == vip.id
        assert acct.platform_fee == (200, 20, 0)

    async def test_updating_default_free_plan_syncs_old_and_new_users_and_modal_error_preserves_form(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
        save_fixture: SaveFixture,
        user: User,
    ) -> None:
        from repalis.account.repository import AccountRepository

        legacy_acct = await create_account(save_fixture, user)
        legacy_org = await create_organization(
            save_fixture, account=legacy_acct, name_prefix="legacy-free"
        )
        vip_acct = await create_account(save_fixture, user)
        vip_org = await create_organization(
            save_fixture, account=vip_acct, name_prefix="vip-override"
        )
        await account_service.set_platform_fee(
            session,
            vip_acct,
            fee_percent=190,
            fee_fixed=15,
            subscription_fee_percent=0,
        )
        await AccountRepository.from_session(session).update(
            vip_acct, update_dict={"platform_fee_overridden": True}, flush=True
        )

        # Seed default Free plan via GET /plans/ (5% + $0.50)
        list_resp = await backoffice_client.get("/plans/")
        assert list_resp.status_code == 200
        plans = await platform_plan_service.list_admin_plans(session)
        free_plan = next(p for p in plans if p.is_default)

        # Edit modal has sync_existing_fees checked by default
        edit_get = await backoffice_client.get(f"/plans/{free_plan.id}/edit")
        assert edit_get.status_code == 200
        assert 'name="sync_existing_fees"' in edit_get.text
        assert 'hx-target="#modal"' in edit_get.text

        # Validation error re-renders the form inside modal with preserved inputs
        bad_post = await backoffice_client.post(
            "/plans/new",
            data={
                "name": "Broken Paid",
                "recurring_interval": "",
                "price_amount": "15.00",
                "fee_percent": "3.00",
                "fee_fixed": "0.30",
                "subscription_fee_percent": "0.00",
                "display_order": "10",
                "is_active": "on",
            },
        )
        assert bad_post.status_code == 200
        assert 'id="platform-plan-form"' in bad_post.text
        assert "Broken Paid" in bad_post.text
        assert "alert alert-error" in bad_post.text

        # Update Free plan from 5% -> 8% with sync checked
        edit_resp = await backoffice_client.post(
            f"/plans/{free_plan.id}/edit",
            data={
                "name": "Free",
                "tier": "Free",
                "description": "Updated Free",
                "recurring_interval": "",
                "price_amount": "0.00",
                "fee_percent": "8.00",
                "fee_fixed": "0.50",
                "subscription_fee_percent": "0.00",
                "features": "All features to sell",
                "display_order": "0",
                "is_active": "on",
                "is_default": "on",
                "sync_existing_fees": "on",
            },
        )
        assert edit_resp.status_code == 307

        await session.refresh(legacy_org)
        await session.refresh(legacy_acct)
        await session.refresh(vip_org)
        await session.refresh(vip_acct)
        assert legacy_org.platform_plan_id == free_plan.id
        assert legacy_acct.platform_fee == (800, 50, 0)
        assert vip_acct.platform_fee == (190, 15, 0)
        assert vip_acct.platform_fee_overridden is True
