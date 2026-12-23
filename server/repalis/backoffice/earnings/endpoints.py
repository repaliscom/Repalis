from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

import stripe as stripe_lib
import structlog
from fastapi import Depends, Query, Request
from sqlalchemy import case, func, select
from sqlalchemy.orm import aliased, selectinload
from tagflow import tag, text

from repalis.backoffice.routing import BackofficeRouter
from repalis.config import settings
from repalis.enums import PaymentProcessor
from repalis.kit.utils import utc_now
from repalis.models import Account, Transaction
from repalis.models.transaction import PlatformFeeType, Processor, TransactionType
from repalis.payment_gateway.service import payment_gateway as payment_gateway_service
from repalis.postgres import AsyncSession, get_db_read_session

from .. import formatters
from ..components import metric_card
from ..layout import layout

log = structlog.get_logger()

router = BackofficeRouter()

PeriodOption = Literal["all", "30d", "7d"]


@dataclass
class _StripeSettlementInfo:
    configured: bool
    mode: str
    account_id: str | None = None
    business_name: str | None = None
    country: str | None = None
    default_currency: str | None = None
    available_balances: list[tuple[str, int]] | None = None
    pending_balances: list[tuple[str, int]] | None = None
    bank_accounts: list[tuple[str, str, str, str]] | None = None
    error: str | None = None


def _period_cutoff(period: PeriodOption) -> datetime | None:
    now = utc_now()
    if period == "7d":
        return now - timedelta(days=7)
    if period == "30d":
        return now - timedelta(days=30)
    return None


def _is_usable_key(key: str) -> bool:
    cleaned = key.strip()
    return bool(cleaned) and "REPLACE" not in cleaned.upper()


def _detect_key_mode(key: str, test_prefix: str, live_prefix: str) -> str:
    if not _is_usable_key(key):
        return "Not Configured"
    if key.startswith(test_prefix):
        return "Test Mode"
    if key.startswith(live_prefix):
        return "Live Mode"
    return "Configured"


async def _fetch_stripe_settlement_info(
    secret_key: str,
) -> _StripeSettlementInfo:
    secret_key = secret_key.strip()
    if not _is_usable_key(secret_key):
        return _StripeSettlementInfo(configured=False, mode="Not Configured")

    mode = _detect_key_mode(secret_key, "sk_test_", "sk_live_")
    info = _StripeSettlementInfo(
        configured=True,
        mode=mode,
        available_balances=[],
        pending_balances=[],
        bank_accounts=[],
    )
    try:
        account = await stripe_lib.Account.retrieve_async(api_key=secret_key)
        info.account_id = account.id
        business_profile = getattr(account, "business_profile", None)
        if business_profile is not None:
            info.business_name = getattr(business_profile, "name", None)
        info.country = getattr(account, "country", None)
        info.default_currency = getattr(account, "default_currency", None)

        external_accounts = getattr(account, "external_accounts", None)
        if external_accounts is not None and hasattr(external_accounts, "data"):
            bank_rows: list[tuple[str, str, str, str]] = []
            for ext in external_accounts.data or []:
                bank_name = str(
                    getattr(ext, "bank_name", None)
                    or getattr(ext, "brand", None)
                    or "Bank Account"
                )
                last4 = str(getattr(ext, "last4", None) or "••••")
                currency = str(getattr(ext, "currency", None) or "usd")
                status = str(getattr(ext, "status", None) or "active")
                bank_rows.append((bank_name, last4, currency, status))
            info.bank_accounts = bank_rows
    except Exception as exc:
        log.warning("backoffice.earnings.stripe_account_error", error=str(exc))
        info.error = str(exc)

    try:
        balance = await stripe_lib.Balance.retrieve_async(api_key=secret_key)
        info.available_balances = [
            (str(entry.currency), int(entry.amount))
            for entry in (getattr(balance, "available", None) or [])
        ]
        info.pending_balances = [
            (str(entry.currency), int(entry.amount))
            for entry in (getattr(balance, "pending", None) or [])
        ]
    except Exception as exc:
        log.warning("backoffice.earnings.stripe_balance_error", error=str(exc))
        if not info.error:
            info.error = str(exc)

    return info


def _fee_type_label(fee_type: str | PlatformFeeType | None) -> str:
    if fee_type is None:
        return "Other"
    mapping: dict[str | PlatformFeeType, str] = {
        PlatformFeeType.payment: "Base Payment Commission",
        PlatformFeeType.subscription: "Recurring Subscription Fee",
        PlatformFeeType.international_payment: "International Card Fee",
        PlatformFeeType.payout: "Payout Processing Fee",
        PlatformFeeType.cross_border_transfer: "Cross-Border Transfer Fee",
        PlatformFeeType.account: "Active Account Monthly Fee",
        PlatformFeeType.dispute: "Dispute Fee Recovery",
        PlatformFeeType.invoice: "Invoice Fee",
        PlatformFeeType.fee_credit: "Promotional / Fee Credits Applied",
        PlatformFeeType.platform: "Legacy Platform Fee",
    }
    return mapping.get(fee_type, str(fee_type).replace("_", " ").title())


def _processor_label(processor: str | Processor | None) -> str:
    if processor is None:
        return "Unknown"
    return str(processor).replace("_", " ").title()


@router.get("/", name="earnings:index")
async def index(
    request: Request,
    period: PeriodOption = Query("all"),
    session: AsyncSession = Depends(get_db_read_session),
) -> None:
    cutoff = _period_cutoff(period)

    # 1. Repalis Platform Commission Ledger (account_id IS NULL, type = balance, platform_fee_type IS NOT NULL)
    fee_where: list[Any] = [
        Transaction.deleted_at.is_(None),
        Transaction.account_id.is_(None),
        Transaction.type == TransactionType.balance,
        Transaction.platform_fee_type.is_not(None),
    ]
    if cutoff is not None:
        fee_where.append(Transaction.created_at >= cutoff)

    fee_breakdown_stmt = (
        select(
            Transaction.platform_fee_type,
            func.coalesce(
                func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0)),
                0,
            ).label("gross_inflow"),
            func.coalesce(
                func.sum(case((Transaction.amount < 0, Transaction.amount), else_=0)),
                0,
            ).label("offsets"),
            func.coalesce(func.sum(Transaction.amount), 0).label("net_amount"),
            func.count(Transaction.id).label("tx_count"),
        )
        .where(*fee_where)
        .group_by(Transaction.platform_fee_type)
        .order_by(func.sum(Transaction.amount).desc())
    )
    fee_rows = (await session.execute(fee_breakdown_stmt)).all()

    gross_commission = sum(int(r.gross_inflow) for r in fee_rows)
    fee_offsets = sum(int(r.offsets) for r in fee_rows)
    net_commission = sum(int(r.net_amount) for r in fee_rows)

    # 2. Processor Gateway Costs (account_id IS NULL, type = processor_fee)
    proc_fee_where: list[Any] = [
        Transaction.deleted_at.is_(None),
        Transaction.account_id.is_(None),
        Transaction.type == TransactionType.processor_fee,
    ]
    if cutoff is not None:
        proc_fee_where.append(Transaction.created_at >= cutoff)

    proc_fee_stmt = (
        select(
            Transaction.processor,
            func.coalesce(func.sum(Transaction.amount), 0).label("total_amount"),
            func.count(Transaction.id).label("tx_count"),
        )
        .where(*proc_fee_where)
        .group_by(Transaction.processor)
        .order_by(func.sum(Transaction.amount).asc())
    )
    proc_fee_rows = (await session.execute(proc_fee_stmt)).all()
    processor_fees_net = sum(int(r.total_amount) for r in proc_fee_rows)
    net_platform_earnings = net_commission + processor_fees_net

    # 3. Gross Payment Volume Processed by Gateway + Currency
    gmv_where: list[Any] = [
        Transaction.deleted_at.is_(None),
        Transaction.type == TransactionType.payment,
        Transaction.amount > 0,
    ]
    if cutoff is not None:
        gmv_where.append(Transaction.created_at >= cutoff)

    gmv_stmt = (
        select(
            Transaction.processor,
            Transaction.currency,
            func.coalesce(func.sum(Transaction.amount), 0).label("gmv_amount"),
            func.coalesce(func.sum(Transaction.tax_amount), 0).label("tax_amount"),
            func.count(Transaction.id).label("tx_count"),
        )
        .where(*gmv_where)
        .group_by(Transaction.processor, Transaction.currency)
        .order_by(func.sum(Transaction.amount).desc())
    )
    gmv_rows = (await session.execute(gmv_stmt)).all()
    total_gmv_usd = sum(
        int(r.gmv_amount) for r in gmv_rows if str(r.currency).lower() == "usd"
    )
    total_payments_count = sum(int(r.tx_count) for r in gmv_rows)

    # 4. Top Seller Accounts by Net Commission Earned
    seller_tx = aliased(Transaction)
    seller_where: list[Any] = [
        Transaction.deleted_at.is_(None),
        Transaction.account_id.is_(None),
        Transaction.type == TransactionType.balance,
        Transaction.platform_fee_type.is_not(None),
        Transaction.balance_correlation_key.is_not(None),
        seller_tx.deleted_at.is_(None),
        seller_tx.account_id.is_not(None),
        seller_tx.balance_correlation_key == Transaction.balance_correlation_key,
        seller_tx.id != Transaction.id,
    ]
    if cutoff is not None:
        seller_where.append(Transaction.created_at >= cutoff)

    top_sellers_stmt = (
        select(
            seller_tx.account_id,
            func.coalesce(
                func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0)),
                0,
            ).label("gross_commission"),
            func.coalesce(
                func.sum(case((Transaction.amount < 0, Transaction.amount), else_=0)),
                0,
            ).label("offsets"),
            func.coalesce(func.sum(Transaction.amount), 0).label("net_commission"),
            func.count(Transaction.id).label("tx_count"),
        )
        .select_from(Transaction)
        .join(
            seller_tx,
            seller_tx.balance_correlation_key == Transaction.balance_correlation_key,
        )
        .where(*seller_where)
        .group_by(seller_tx.account_id)
        .order_by(func.sum(Transaction.amount).desc())
        .limit(20)
    )
    seller_rows = (await session.execute(top_sellers_stmt)).all()

    account_ids = [r.account_id for r in seller_rows if r.account_id is not None]
    accounts_by_id: dict[Any, Account] = {}
    if account_ids:
        accounts = (
            await session.scalars(
                select(Account)
                .options(selectinload(Account.organizations))
                .where(Account.id.in_(account_ids))
            )
        ).all()
        accounts_by_id = {acc.id: acc for acc in accounts}

    stripe_creds = await payment_gateway_service.get_effective_credentials(
        session, PaymentProcessor.stripe
    )
    rzp_creds = await payment_gateway_service.get_effective_credentials(
        session, PaymentProcessor.razorpay
    )
    stripe_info = await _fetch_stripe_settlement_info(
        stripe_creds.get("secret_key", "")
    )
    razorpay_key_id = rzp_creds.get("key_id", "").strip()
    razorpay_configured = _is_usable_key(razorpay_key_id) and _is_usable_key(
        rzp_creds.get("key_secret", "")
    )
    razorpay_mode = _detect_key_mode(razorpay_key_id, "rzp_test_", "rzp_live_")

    with layout(
        request,
        [("Commission Earnings", str(request.url_for("earnings:index")))],
        "earnings:index",
    ):
        with tag.div(classes="flex flex-col gap-8"):
            # Header + Timeframe Pills
            with tag.div(classes="flex flex-wrap items-center justify-between gap-4"):
                with tag.div(classes="flex flex-col gap-1"):
                    with tag.h1(classes="text-2xl font-medium tracking-tight"):
                        text("Commission Earnings & Settlements")
                    with tag.p(classes="text-sm text-base-content/60"):
                        text(
                            "Track Repalis platform fees earned, processor costs, per-seller commissions, and where funds settle."
                        )

                with tag.div(classes="join"):
                    for opt, label in [
                        ("all", "All Time"),
                        ("30d", "Last 30 Days"),
                        ("7d", "Last 7 Days"),
                    ]:
                        btn_classes = (
                            "btn btn-sm join-item btn-primary"
                            if period == opt
                            else "btn btn-sm join-item btn-ghost border border-base-300"
                        )
                        with tag.a(
                            href=f"{request.url_for('earnings:index')}?period={opt}",
                            classes=btn_classes,
                        ):
                            text(label)

            # Top 4 KPI Cards
            with tag.div(
                classes="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
            ):
                with metric_card(
                    "Gross Commission Billed",
                    formatters.currency(gross_commission, "usd"),
                    subtitle=(
                        f"Credits / reversals: {formatters.currency(fee_offsets, 'usd')}"
                        if fee_offsets < 0
                        else "No credits or reversals"
                    ),
                ):
                    pass
                with metric_card(
                    "Net Commission Earned",
                    formatters.currency(net_commission, "usd"),
                    subtitle="After seller fee credits & refund reversals",
                    trend="up" if net_commission > 0 else "neutral",
                ):
                    pass
                with metric_card(
                    "Gateway Processing Costs",
                    formatters.currency(abs(processor_fees_net), "usd"),
                    subtitle="Total processor fees deducted by gateways",
                ):
                    pass
                with metric_card(
                    "Net Platform Earnings",
                    formatters.currency(net_platform_earnings, "usd"),
                    subtitle=(
                        f"{total_payments_count} successful payments ({formatters.currency(total_gmv_usd, 'usd')} USD GMV)"
                        if total_gmv_usd > 0
                        else f"{total_payments_count} successful payments processed"
                    ),
                    trend="up" if net_platform_earnings > 0 else "neutral",
                ):
                    pass

            # Platform Settlement Accounts (Where Repalis Funds Settle)
            with tag.div(classes="flex flex-col gap-3"):
                with tag.h2(classes="text-base font-medium"):
                    text("Platform Settlement Accounts")
                with tag.div(classes="grid grid-cols-1 gap-4 lg:grid-cols-2"):
                    # Stripe Card
                    with tag.div(
                        classes="card rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
                    ):
                        with tag.div(classes="flex items-center justify-between gap-2"):
                            with tag.div(classes="flex items-center gap-2.5"):
                                with tag.span(
                                    classes="icon-credit-card text-[18px] text-base-content/70"
                                ):
                                    pass
                                with tag.div():
                                    with tag.div(classes="font-medium text-sm"):
                                        text("Stripe Platform Account")
                                    with tag.div(
                                        classes="text-xs text-base-content/50"
                                    ):
                                        text(
                                            stripe_info.account_id
                                            or "Global cards, Apple Pay, Google Pay, Connect payouts"
                                        )
                            with tag.span(
                                classes=(
                                    "badge badge-success badge-sm"
                                    if stripe_info.configured and not stripe_info.error
                                    else "badge badge-warning badge-sm"
                                    if stripe_info.configured
                                    else "badge badge-ghost badge-sm"
                                )
                            ):
                                text(stripe_info.mode)

                        if stripe_info.configured:
                            with tag.div(
                                classes="grid grid-cols-2 gap-3 text-xs border-t border-base-200 pt-3"
                            ):
                                with tag.div():
                                    with tag.div(classes="text-base-content/50"):
                                        text("Available Balance")
                                    if stripe_info.available_balances:
                                        for curr, amt in stripe_info.available_balances:
                                            with tag.div(
                                                classes="font-mono text-sm font-medium mt-0.5"
                                            ):
                                                text(formatters.currency(amt, curr))
                                    else:
                                        with tag.div(
                                            classes="font-mono text-sm text-base-content/60 mt-0.5"
                                        ):
                                            text("—")
                                with tag.div():
                                    with tag.div(classes="text-base-content/50"):
                                        text("Pending Settlement")
                                    if stripe_info.pending_balances:
                                        for curr, amt in stripe_info.pending_balances:
                                            with tag.div(
                                                classes="font-mono text-sm font-medium mt-0.5"
                                            ):
                                                text(formatters.currency(amt, curr))
                                    else:
                                        with tag.div(
                                            classes="font-mono text-sm text-base-content/60 mt-0.5"
                                        ):
                                            text("—")

                            if stripe_info.bank_accounts:
                                with tag.div(
                                    classes="border-t border-base-200 pt-3 flex flex-col gap-1.5"
                                ):
                                    with tag.div(
                                        classes="text-xs font-medium text-base-content/60"
                                    ):
                                        text("Linked Settlement Bank Accounts")
                                    for (
                                        bank_name,
                                        last4,
                                        curr,
                                        bank_status,
                                    ) in stripe_info.bank_accounts:
                                        with tag.div(
                                            classes="flex items-center justify-between text-xs"
                                        ):
                                            with tag.span(classes="font-mono"):
                                                text(
                                                    f"{bank_name} ••••{last4} ({curr.upper()})"
                                                )
                                            with tag.span(
                                                classes="badge badge-ghost badge-xs"
                                            ):
                                                text(bank_status)
                            elif stripe_info.business_name:
                                with tag.div(
                                    classes="border-t border-base-200 pt-3 text-xs text-base-content/60"
                                ):
                                    text(
                                        f"Settles via Stripe Dashboard for {stripe_info.business_name}"
                                        + (
                                            f" ({stripe_info.country})"
                                            if stripe_info.country
                                            else ""
                                        )
                                    )
                            if stripe_info.error:
                                with tag.div(classes="text-xs text-warning"):
                                    text(f"Stripe API note: {stripe_info.error}")
                        else:
                            with tag.p(
                                classes="text-xs text-base-content/50 border-t border-base-200 pt-3"
                            ):
                                text(
                                    "Set REPALIS_STRIPE_SECRET_KEY in server/.env to inspect live platform balances and payout destination bank details."
                                )

                    # Razorpay Card
                    with tag.div(
                        classes="card rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
                    ):
                        with tag.div(classes="flex items-center justify-between gap-2"):
                            with tag.div(classes="flex items-center gap-2.5"):
                                with tag.span(
                                    classes="icon-landmark text-[18px] text-base-content/70"
                                ):
                                    pass
                                with tag.div():
                                    with tag.div(classes="font-medium text-sm"):
                                        text("Razorpay Merchant Account")
                                    with tag.div(
                                        classes="text-xs text-base-content/50"
                                    ):
                                        text(
                                            f"Key ID: {razorpay_key_id[:16]}..."
                                            if razorpay_key_id
                                            else "UPI, NetBanking, Wallets, Indian & International Cards"
                                        )
                            with tag.span(
                                classes=(
                                    "badge badge-success badge-sm"
                                    if razorpay_configured
                                    else "badge badge-ghost badge-sm"
                                )
                            ):
                                text(razorpay_mode)

                        with tag.div(
                            classes="grid grid-cols-2 gap-3 text-xs border-t border-base-200 pt-3"
                        ):
                            with tag.div():
                                with tag.div(classes="text-base-content/50"):
                                    text("Settlement Destination")
                                with tag.div(classes="font-medium text-sm mt-0.5"):
                                    text("Razorpay Registered Bank (T+2)")
                            with tag.div():
                                with tag.div(classes="text-base-content/50"):
                                    text("Primary Settlement Currency")
                                with tag.div(
                                    classes="font-mono text-sm font-medium mt-0.5"
                                ):
                                    text("INR / Multi-currency")

                        with tag.div(
                            classes="border-t border-base-200 pt-3 text-xs text-base-content/50"
                        ):
                            if razorpay_configured:
                                text(
                                    "Razorpay credentials configured. Repalis collects buyer payments into your Razorpay merchant account and tracks seller net earnings in the Repalis ledger."
                                )
                            else:
                                text(
                                    "Add REPALIS_RAZORPAY_KEY_ID, REPALIS_RAZORPAY_KEY_SECRET, and REPALIS_RAZORPAY_WEBHOOK_SECRET in server/.env to enable Razorpay checkout."
                                )

            # Commission Breakdown by Fee Type & Payment Volume by Gateway
            with tag.div(classes="grid grid-cols-1 gap-6 lg:grid-cols-2"):
                # Breakdown by Fee Type
                with tag.div(
                    classes="card rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
                ):
                    with tag.h2(classes="text-base font-medium"):
                        text("Commission Breakdown by Fee Type")
                    with tag.div(classes="overflow-x-auto"):
                        with tag.table(classes="table table-sm w-full"):
                            with tag.thead():
                                with tag.tr():
                                    with tag.th():
                                        text("Fee Category")
                                    with tag.th(classes="text-right"):
                                        text("Entries")
                                    with tag.th(classes="text-right"):
                                        text("Net Amount")
                            with tag.tbody():
                                if not fee_rows:
                                    with tag.tr():
                                        with tag.td(
                                            colspan="3",
                                            classes="text-center text-xs text-base-content/50 py-6",
                                        ):
                                            text(
                                                "No commission transactions recorded for this period yet."
                                            )
                                for row in fee_rows:
                                    with tag.tr():
                                        with tag.td(classes="text-xs font-medium"):
                                            text(_fee_type_label(row.platform_fee_type))
                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/60"
                                        ):
                                            text(str(row.tx_count))
                                        with tag.td(
                                            classes="text-right font-mono text-xs font-medium"
                                        ):
                                            text(
                                                formatters.currency(
                                                    int(row.net_amount), "usd"
                                                )
                                            )

                # Payment Volume by Gateway
                with tag.div(
                    classes="card rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
                ):
                    with tag.h2(classes="text-base font-medium"):
                        text("Processed Volume by Payment Gateway")
                    with tag.div(classes="overflow-x-auto"):
                        with tag.table(classes="table table-sm w-full"):
                            with tag.thead():
                                with tag.tr():
                                    with tag.th():
                                        text("Gateway")
                                    with tag.th():
                                        text("Currency")
                                    with tag.th(classes="text-right"):
                                        text("Payments")
                                    with tag.th(classes="text-right"):
                                        text("Volume")
                            with tag.tbody():
                                if not gmv_rows:
                                    with tag.tr():
                                        with tag.td(
                                            colspan="4",
                                            classes="text-center text-xs text-base-content/50 py-6",
                                        ):
                                            text(
                                                "No captured payment transactions recorded yet."
                                            )
                                for row in gmv_rows:
                                    curr = str(row.currency or "usd")
                                    with tag.tr():
                                        with tag.td(classes="text-xs font-medium"):
                                            text(_processor_label(row.processor))
                                        with tag.td(
                                            classes="font-mono text-xs uppercase text-base-content/60"
                                        ):
                                            text(curr)
                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/60"
                                        ):
                                            text(str(row.tx_count))
                                        with tag.td(
                                            classes="text-right font-mono text-xs font-medium"
                                        ):
                                            text(
                                                formatters.currency(
                                                    int(row.gmv_amount), curr
                                                )
                                            )

            # Top Organizations by Commission Generated
            with tag.div(
                classes="card rounded-2xl border border-base-200 bg-base-100 p-5 flex flex-col gap-4"
            ):
                with tag.div(classes="flex items-center justify-between"):
                    with tag.h2(classes="text-base font-medium"):
                        text("Top Sellers by Commission Earned")
                    with tag.span(classes="text-xs text-base-content/50"):
                        text(f"Showing top {len(seller_rows)} seller accounts")

                with tag.div(classes="overflow-x-auto"):
                    with tag.table(classes="table table-sm w-full"):
                        with tag.thead():
                            with tag.tr():
                                with tag.th():
                                    text("Seller / Organization")
                                with tag.th():
                                    text("Active Fee Rate")
                                with tag.th(classes="text-right"):
                                    text("Fee Entries")
                                with tag.th(classes="text-right"):
                                    text("Gross Billed")
                                with tag.th(classes="text-right"):
                                    text("Credits / Reversals")
                                with tag.th(classes="text-right"):
                                    text("Net Commission")
                        with tag.tbody():
                            if not seller_rows:
                                with tag.tr():
                                    with tag.td(
                                        colspan="6",
                                        classes="text-center text-xs text-base-content/50 py-6",
                                    ):
                                        text("No seller commissions generated yet.")
                            for row in seller_rows:
                                acc = accounts_by_id.get(row.account_id)
                                orgs = acc.organizations if acc is not None else []
                                primary_org = orgs[0] if orgs else None
                                fee_bp, fee_fixed, _ = (
                                    acc.platform_fee
                                    if acc is not None
                                    else (
                                        settings.PLATFORM_FEE_BASIS_POINTS,
                                        settings.PLATFORM_FEE_FIXED,
                                        settings.PLATFORM_SUBSCRIPTION_FEE_BASIS_POINTS,
                                    )
                                )
                                rate_label = (
                                    f"{fee_bp / 100:.2f}% + ${fee_fixed / 100:.2f}"
                                )
                                is_custom = bool(acc and acc.platform_fee_overridden)

                                with tag.tr():
                                    with tag.td():
                                        if primary_org is not None:
                                            with tag.a(
                                                href=str(
                                                    request.url_for(
                                                        "organizations:detail",
                                                        organization_id=primary_org.id,
                                                    )
                                                ),
                                                classes="link link-hover font-medium text-xs",
                                            ):
                                                text(primary_org.name)
                                            if len(orgs) > 1:
                                                with tag.span(
                                                    classes="text-xs text-base-content/50 ml-1"
                                                ):
                                                    text(f"(+{len(orgs) - 1} more)")
                                        else:
                                            with tag.span(
                                                classes="font-mono text-xs text-base-content/60"
                                            ):
                                                text(str(row.account_id))
                                    with tag.td():
                                        with tag.div(
                                            classes="flex items-center gap-1.5"
                                        ):
                                            with tag.span(classes="font-mono text-xs"):
                                                text(rate_label)
                                            with tag.span(
                                                classes=(
                                                    "badge badge-accent badge-xs"
                                                    if is_custom
                                                    else "badge badge-ghost badge-xs"
                                                )
                                            ):
                                                text(
                                                    "VIP Override"
                                                    if is_custom
                                                    else "Plan"
                                                )
                                    with tag.td(
                                        classes="text-right font-mono text-xs text-base-content/60"
                                    ):
                                        text(str(row.tx_count))
                                    with tag.td(classes="text-right font-mono text-xs"):
                                        text(
                                            formatters.currency(
                                                int(row.gross_commission), "usd"
                                            )
                                        )
                                    with tag.td(
                                        classes="text-right font-mono text-xs text-base-content/60"
                                    ):
                                        text(
                                            formatters.currency(int(row.offsets), "usd")
                                        )
                                    with tag.td(
                                        classes="text-right font-mono text-xs font-medium"
                                    ):
                                        text(
                                            formatters.currency(
                                                int(row.net_commission), "usd"
                                            )
                                        )
