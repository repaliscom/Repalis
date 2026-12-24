from collections.abc import AsyncGenerator

import httpx2
import pytest

from repalis.backoffice.app import app as backoffice_app
from repalis.backoffice.dependencies import get_admin
from repalis.config import settings
from repalis.enums import PaymentProcessor
from repalis.models.backoffice_user_session import BackofficeUserSession
from repalis.payment_gateway.service import (
    payment_gateway as payment_gateway_service,
)
from repalis.postgres import AsyncSession, get_db_session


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
class TestBackofficeGateways:
    async def test_gateways_list_seeds_and_renders(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
    ) -> None:
        resp = await backoffice_client.get("/gateways/")
        assert resp.status_code == 200
        assert "Payment Gateways" in resp.text
        assert "Stripe" in resp.text
        assert "Razorpay" in resp.text
        assert "Add Keys" in resp.text
        assert "Activate" in resp.text

        gateways = await payment_gateway_service.list_gateways(session)
        assert [g.processor for g in gateways] == [
            PaymentProcessor.stripe,
            PaymentProcessor.razorpay,
        ]
        assert gateways[0].is_enabled is False
        assert gateways[0].is_default is False
        assert gateways[1].is_enabled is False
        assert gateways[1].is_default is False

    async def test_can_deactivate_all_gateways_and_remove_only_active_keys(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "")
        monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "")
        monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "")
        await payment_gateway_service.ensure_seeded(session)
        razorpay_gw = await payment_gateway_service.get_by_processor(
            session, PaymentProcessor.razorpay
        )
        assert razorpay_gw is not None

        # Save keys: stays deactivated until explicitly activated
        save_resp = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/credentials",
            data={
                "key_id": "rzp_test_only123",
                "key_secret": "rzp_secret_only123",
            },
        )
        assert save_resp.status_code == 303
        await session.refresh(razorpay_gw)
        assert razorpay_gw.is_enabled is False

        # Activate Razorpay
        await payment_gateway_service.toggle(session, razorpay_gw, enabled=True)
        await session.refresh(razorpay_gw)
        assert razorpay_gw.is_enabled is True

        # Deactivate even though it is the only active gateway
        deact_resp = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/toggle",
            data={"enabled": "false"},
        )
        assert deact_resp.status_code == 303
        await session.refresh(razorpay_gw)
        assert razorpay_gw.is_enabled is False

        # Activate again, then remove keys cleanly without .env fallback
        await payment_gateway_service.toggle(session, razorpay_gw, enabled=True)
        remove_resp = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/credentials/remove"
        )
        assert remove_resp.status_code == 303
        await session.refresh(razorpay_gw)
        assert razorpay_gw.credentials_encrypted is None
        assert razorpay_gw.is_enabled is False

    async def test_enable_razorpay_set_default_and_toggle_via_http(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_123")
        monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_123")
        monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "rzp_secret_123")

        await payment_gateway_service.ensure_seeded(session)
        razorpay_gw = await payment_gateway_service.get_by_processor(
            session, PaymentProcessor.razorpay
        )
        assert razorpay_gw is not None

        # Activate both Stripe and Razorpay, set Razorpay as default
        stripe_gw = await payment_gateway_service.get_by_processor(
            session, PaymentProcessor.stripe
        )
        assert stripe_gw is not None
        await payment_gateway_service.toggle(session, stripe_gw, enabled=True)

        # Activate Razorpay
        resp_enable = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/toggle",
            data={"enabled": "true"},
        )
        assert resp_enable.status_code == 303

        # Set Razorpay as default
        resp_default = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/default",
        )
        assert resp_default.status_code == 303

        await session.refresh(razorpay_gw)
        assert razorpay_gw.is_enabled is True
        assert razorpay_gw.is_default is True

        # Disable Stripe (now safe because Razorpay is enabled)
        stripe_gw = await payment_gateway_service.get_by_processor(
            session, PaymentProcessor.stripe
        )
        assert stripe_gw is not None
        resp_disable_stripe = await backoffice_client.post(
            f"/gateways/{stripe_gw.id}/toggle",
            data={"enabled": "false"},
        )
        assert resp_disable_stripe.status_code == 303
        await session.refresh(stripe_gw)
        assert stripe_gw.is_enabled is False

        # Routing check selects Razorpay
        chosen = await payment_gateway_service.select_gateway_for_checkout(
            session, currency="usd"
        )
        assert chosen == PaymentProcessor.razorpay

    async def test_add_update_mask_and_remove_api_keys_in_backoffice(
        self,
        backoffice_client: httpx2.AsyncClient,
        session: AsyncSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "")
        monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "")
        monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")

        await payment_gateway_service.ensure_seeded(session)
        razorpay_gw = await payment_gateway_service.get_by_processor(
            session, PaymentProcessor.razorpay
        )
        assert razorpay_gw is not None

        # Open modal form
        modal_resp = await backoffice_client.get(
            f"/gateways/{razorpay_gw.id}/credentials"
        )
        assert modal_resp.status_code == 200
        assert "Razorpay API Keys" in modal_resp.text

        # Reject invalid prefix
        bad_save = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/credentials",
            data={
                "key_id": "invalid_key",
                "key_secret": "secret_123456",
            },
        )
        assert bad_save.status_code == 200
        assert "must start with" in bad_save.text

        # Save valid Razorpay keys
        raw_secret = "rzp_super_secret_9876"
        good_save = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/credentials",
            data={
                "key_id": "rzp_test_live123456",
                "key_secret": raw_secret,
                "webhook_secret": "whsec_rzp_abcd",
            },
        )
        assert good_save.status_code == 303

        # Secrets must be encrypted in DB and masked in HTML
        await session.refresh(razorpay_gw)
        assert razorpay_gw.credentials_encrypted is not None
        assert raw_secret not in razorpay_gw.credentials_encrypted.encrypted_value

        effective = await payment_gateway_service.get_effective_credentials(
            session, PaymentProcessor.razorpay
        )
        assert effective["key_id"] == "rzp_test_live123456"
        assert effective["key_secret"] == raw_secret
        assert effective["webhook_secret"] == "whsec_rzp_abcd"

        list_resp = await backoffice_client.get("/gateways/")
        assert list_resp.status_code == 200
        assert raw_secret not in list_resp.text
        assert "Test" in list_resp.text

        # Enable Razorpay now without touching .env
        enable_resp = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/toggle",
            data={"enabled": "true"},
        )
        assert enable_resp.status_code == 303
        await session.refresh(razorpay_gw)
        assert razorpay_gw.is_enabled is True

        # Partial update keeping existing secret
        partial_save = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/credentials",
            data={
                "key_id": "rzp_test_updated999",
                "key_secret": "",
            },
        )
        assert partial_save.status_code == 303
        effective_after = await payment_gateway_service.get_effective_credentials(
            session, PaymentProcessor.razorpay
        )
        assert effective_after["key_id"] == "rzp_test_updated999"
        assert effective_after["key_secret"] == raw_secret

        # Removing Backoffice keys disables Razorpay safely (since Stripe is active)
        remove_resp = await backoffice_client.post(
            f"/gateways/{razorpay_gw.id}/credentials/remove"
        )
        assert remove_resp.status_code == 303
        await session.refresh(razorpay_gw)
        assert razorpay_gw.credentials_encrypted is None
        assert razorpay_gw.is_enabled is False
