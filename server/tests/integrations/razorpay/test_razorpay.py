import hashlib
import hmac
import json

import pytest
from httpx2 import AsyncClient
from pytest_mock import MockerFixture

from repalis.config import settings
from repalis.enums import PaymentProcessor
from repalis.integrations.razorpay.service import razorpay as razorpay_service
from repalis.models import Product
from repalis.models.checkout import CheckoutStatus
from repalis.models.payment_gateway import PaymentGateway
from repalis.models.transaction import TransactionType
from repalis.postgres import AsyncSession
from repalis.tax.calculation import TaxCalculationService
from repalis.transaction.service.payment import (
    payment_transaction as payment_transaction_service,
)
from tests.fixtures.database import SaveFixture
from tests.fixtures.random_objects import create_checkout


@pytest.mark.anyio
class TestRazorpayIntegration:
    async def test_payment_and_webhook_signature_verification(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "rzp_secret_abc")
        monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec_xyz")

        order_id = "order_Test123"
        payment_id = "pay_Test456"
        good_sig = hmac.new(
            b"rzp_secret_abc",
            f"{order_id}|{payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()

        assert (
            razorpay_service.verify_payment_signature(
                razorpay_order_id=order_id,
                razorpay_payment_id=payment_id,
                razorpay_signature=good_sig,
            )
            is True
        )
        assert (
            razorpay_service.verify_payment_signature(
                razorpay_order_id=order_id,
                razorpay_payment_id=payment_id,
                razorpay_signature="bad_sig",
            )
            is False
        )

        body = b'{"event":"payment.captured","payload":{}}'
        wh_sig = hmac.new(b"whsec_xyz", body, hashlib.sha256).hexdigest()
        assert razorpay_service.verify_webhook_signature(body, wh_sig) is True
        assert razorpay_service.verify_webhook_signature(body, "invalid") is False

    async def test_webhook_rejects_invalid_and_accepts_valid_signature(
        self,
        client: AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
    ) -> None:
        monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec_test_123")
        enqueue_mock = mocker.patch(
            "repalis.external_event.service.enqueue_job", autospec=True
        )

        payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_hook_1", "amount": 50000}}},
        }
        raw = json.dumps(payload).encode()

        bad_resp = await client.post(
            "/v1/integrations/razorpay/webhook",
            content=raw,
            headers={
                "X-Razorpay-Signature": "wrong",
                "Content-Type": "application/json",
            },
        )
        assert bad_resp.status_code == 401

        good_sig = hmac.new(b"whsec_test_123", raw, hashlib.sha256).hexdigest()
        ok_resp = await client.post(
            "/v1/integrations/razorpay/webhook",
            content=raw,
            headers={
                "X-Razorpay-Signature": good_sig,
                "X-Razorpay-Event-Id": "evt_rzp_1",
                "Content-Type": "application/json",
            },
        )
        assert ok_resp.status_code == 202
        enqueue_mock.assert_called_once()

    async def test_checkout_prepare_and_confirm_razorpay(
        self,
        client: AsyncClient,
        session: AsyncSession,
        save_fixture: SaveFixture,
        product_one_time: Product,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
    ) -> None:
        monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_key")
        monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "rzp_test_secret")

        gateway = PaymentGateway(
            processor=PaymentProcessor.razorpay,
            display_name="Razorpay",
            is_enabled=True,
            is_default=True,
            supported_currencies=["inr", "usd"],
            display_order=10,
            settings_metadata={},
        )
        await save_fixture(gateway)

        checkout = await create_checkout(
            save_fixture,
            products=[product_one_time],
            payment_processor=PaymentProcessor.razorpay,
            payment_processor_metadata={"key_id": "rzp_test_key"},
        )

        mocker.patch.object(
            razorpay_service,
            "create_order",
            return_value={
                "id": "order_RzpPrepare1",
                "amount": checkout.total_amount,
                "currency": checkout.currency.upper(),
            },
        )
        tax_mock = mocker.MagicMock(spec=TaxCalculationService)
        tax_mock.calculate.return_value = (
            {
                "amount": 0,
                "currency": checkout.currency,
                "tax_behavior": "exclusive",
                "tax_breakdown": [],
                "tax_rate": None,
                "taxability_reason": None,
                "processor_id": None,
            },
            None,
        )
        mocker.patch(
            "repalis.checkout.service.tax_calculation_service",
            new=tax_mock,
        )

        # Prepare order
        prep_resp = await client.post(
            f"/v1/checkouts/client/{checkout.client_secret}/razorpay-order",
            json={
                "customer_email": "buyer@example.com",
                "customer_name": "Dev Buyer",
                "customer_billing_address": {
                    "country": "IN",
                    "line1": "MG Road",
                    "city": "Bengaluru",
                    "postal_code": "560001",
                    "state": "KA",
                },
            },
        )
        assert prep_resp.status_code == 200
        prep_data = prep_resp.json()
        assert prep_data["payment_processor"] == "razorpay"
        assert prep_data["payment_processor_metadata"]["order_id"] == "order_RzpPrepare1"

        # Confirm after Razorpay modal completion
        payment_id = "pay_RzpDone1"
        signature = hmac.new(
            b"rzp_test_secret",
            f"order_RzpPrepare1|{payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()

        mocker.patch.object(
            razorpay_service,
            "get_payment",
            return_value={
                "id": payment_id,
                "order_id": "order_RzpPrepare1",
                "amount": checkout.total_amount,
                "currency": checkout.currency.upper(),
                "status": "captured",
                "method": "upi",
                "vpa": "buyer@okaxis",
                "email": "buyer@example.com",
                "fee": 200,
                "notes": {},
            },
        )

        confirm_resp = await client.post(
            f"/v1/checkouts/client/{checkout.client_secret}/confirm",
            json={
                "razorpay_order_id": "order_RzpPrepare1",
                "razorpay_payment_id": payment_id,
                "razorpay_signature": signature,
            },
        )
        assert confirm_resp.status_code == 200
        confirm_data = confirm_resp.json()
        assert confirm_data["status"] == CheckoutStatus.confirmed

        payment_tx = await payment_transaction_service.get_by_charge_id(
            session, payment_id
        )
        assert payment_tx is not None
        assert payment_tx.amount == checkout.net_amount
