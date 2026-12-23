from collections.abc import AsyncGenerator

import httpx2
import pytest

from repalis.backoffice.app import app as backoffice_app
from repalis.backoffice.dependencies import get_admin
from repalis.models import Account, Organization, Transaction
from repalis.models.backoffice_user_session import BackofficeUserSession
from repalis.models.transaction import PlatformFeeType, Processor, TransactionType
from repalis.models.user import User
from repalis.postgres import AsyncSession, get_db_read_session, get_db_session
from tests.fixtures.database import SaveFixture
from tests.fixtures.random_objects import create_account, create_organization


@pytest.fixture
async def backoffice_client(
    session: AsyncSession, backoffice_user_session: BackofficeUserSession
) -> AsyncGenerator[httpx2.AsyncClient]:
    backoffice_app.dependency_overrides[get_db_session] = lambda: session
    backoffice_app.dependency_overrides[get_db_read_session] = lambda: session
    backoffice_app.dependency_overrides[get_admin] = lambda: backoffice_user_session
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=backoffice_app),
            base_url="http://test",
        ) as client:
            yield client
    finally:
        backoffice_app.dependency_overrides.pop(get_db_session, None)
        backoffice_app.dependency_overrides.pop(get_db_read_session, None)
        backoffice_app.dependency_overrides.pop(get_admin, None)


@pytest.mark.anyio
class TestBackofficeEarnings:
    async def test_earnings_aggregates_commissions_and_settlements(
        self,
        backoffice_client: httpx2.AsyncClient,
        save_fixture: SaveFixture,
        user: User,
    ) -> None:
        seller_account: Account = await create_account(save_fixture, user)
        seller_account.platform_fee_overridden = True
        await save_fixture(seller_account)
        seller_org: Organization = await create_organization(
            save_fixture, seller_account
        )

        # Gross payment of $100.00
        payment_tx = Transaction(
            type=TransactionType.payment,
            processor=Processor.stripe,
            currency="usd",
            amount=10000,
            account_currency="usd",
            account_amount=10000,
            tax_amount=0,
            charge_id="ch_earnings_test_1",
        )
        await save_fixture(payment_tx)

        # Gateway processing cost of -$3.20
        proc_fee_tx = Transaction(
            type=TransactionType.processor_fee,
            processor=Processor.stripe,
            currency="usd",
            amount=-320,
            account_currency="usd",
            account_amount=-320,
            tax_amount=0,
        )
        await save_fixture(proc_fee_tx)

        # Repalis payment commission of $5.50
        corr_key = "corr_earnings_1"
        seller_fee_tx = Transaction(
            account_id=seller_account.id,
            type=TransactionType.balance,
            currency="usd",
            amount=-550,
            account_currency="usd",
            account_amount=-550,
            tax_amount=0,
            balance_correlation_key=corr_key,
            platform_fee_type=PlatformFeeType.payment,
        )
        repalis_fee_tx = Transaction(
            account_id=None,
            type=TransactionType.balance,
            currency="usd",
            amount=550,
            account_currency="usd",
            account_amount=550,
            tax_amount=0,
            balance_correlation_key=corr_key,
            platform_fee_type=PlatformFeeType.payment,
        )
        await save_fixture(seller_fee_tx)
        await save_fixture(repalis_fee_tx)

        resp = await backoffice_client.get("/earnings/")
        assert resp.status_code == 200
        assert "Commission Earnings &amp; Settlements" in resp.text
        assert "$5.50" in resp.text
        assert "$3.20" in resp.text
        assert "$2.30" in resp.text  # Net platform earnings: 5.50 - 3.20
        assert seller_org.name in resp.text
        assert "VIP Override" in resp.text

        resp_7d = await backoffice_client.get("/earnings/?period=7d")
        assert resp_7d.status_code == 200
