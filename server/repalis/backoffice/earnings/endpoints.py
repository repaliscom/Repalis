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
        return "Not set"
    if key.startswith(test_prefix):
        return "Test Mode"
    if key.startswith(live_prefix):
        return "Live"
    return "Configured"


def _status_dot(color_class: str, label: str) -> None:
    with tag.span(
        classes="inline-flex items-center gap-1.5 text-xs font-medium text-base-content/70"
    ):
        with tag.span(classes=f"h-1.5 w-1.5 rounded-full {color_class}"):
            pass
        text(label)


async def _fetch_stripe_settlement_info(
    secret_key: str,
) -> _StripeSettlementInfo:
    secret_key = secret_key.strip()
    if not _is_usable_key(secret_key):
        return _StripeSettlementInfo(configured=False, mode="Not set")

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
        PlatformFeeType.payment: "Base Commission",
        PlatformFeeType.subscription: "Subscription Fee",
        PlatformFeeType.international_payment: "International Fee",
        PlatformFeeType.payout: "Payout Fee",
        PlatformFeeType.cross_border_transfer: "Cross-Border Fee",
        PlatformFeeType.account: "Account Fee",
        PlatformFeeType.dispute: "Dispute Recovery",
        PlatformFeeType.invoice: "Invoice Fee",
        PlatformFeeType.fee_credit: "Fee Credits",
        PlatformFeeType.platform: "Platform Fee",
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

    gateways_url = str(request.url_for("gateways:list"))

    with layout(
        request,
        [("Earnings", str(request.url_for("earnings:index")))],
        "earnings:index",
    ):
        with tag.div(classes="flex flex-col gap-6"):
            # Header
            with tag.div(classes="flex flex-wrap items-end justify-between gap-4"):
                with tag.div(classes="flex flex-col gap-1"):
                    with tag.h1(classes="text-2xl font-medium tracking-tight"):
                        text("Earnings")
                    with tag.p(classes="text-sm text-base-content/50"):
                        text("Platform commission, gateway fees, and settlements.")

                with tag.div(classes="flex items-center gap-2"):
                    with tag.div(
                        classes="inline-flex rounded-xl border border-base-200 bg-base-100 p-0.5"
                    ):
                        for opt, label in [
                            ("all", "All"),
                            ("30d", "30d"),
                            ("7d", "7d"),
                        ]:
                            pill_cls = (
                                "rounded-lg bg-base-content px-3 py-1.5 text-xs font-medium text-base-100"
                                if period == opt
                                else "rounded-lg px-3 py-1.5 text-xs text-base-content/60 hover:text-base-content"
                            )
                            with tag.a(
                                href=f"{request.url_for('earnings:index')}?period={opt}",
                                classes=pill_cls,
                            ):
                                text(label)

                    with tag.a(
                        href=gateways_url,
                        classes="btn btn-sm btn-ghost border border-base-200 bg-base-100 font-normal hover:bg-base-200/60",
                    ):
                        text("Gateways")
                        with tag.span(
                            classes="icon-arrow-right text-[14px] opacity-60"
                        ):
                            pass

            # 4 Minimal KPI Cards
            with tag.div(
                classes="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
            ):
                with metric_card(
                    "Net Earnings",
                    formatters.currency(net_platform_earnings, "usd"),
                    trend="up" if net_platform_earnings > 0 else None,
                ):
                    pass
                with metric_card(
                    "Commission",
                    formatters.currency(net_commission, "usd"),
                    subtitle=(
                        f"{formatters.currency(gross_commission, 'usd')} gross · {formatters.currency(fee_offsets, 'usd')} reversals"
                        if fee_offsets < 0
                        else None
                    ),
                ):
                    pass
                with metric_card(
                    "Gateway Fees",
                    formatters.currency(abs(processor_fees_net), "usd"),
                ):
                    pass
                with metric_card(
                    "Payments",
                    str(total_payments_count),
                    subtitle=(
                        f"{formatters.currency(total_gmv_usd, 'usd')} USD volume"
                        if total_gmv_usd > 0
                        else None
                    ),
                ):
                    pass

            # Compact Settlement Strip
            with tag.div(classes="grid grid-cols-1 gap-4 lg:grid-cols-2"):
                # Razorpay
                with tag.div(
                    classes="flex items-center justify-between gap-4 rounded-2xl border border-base-200 bg-base-100 px-5 py-4"
                ):
                    with tag.div(classes="flex items-center gap-3.5 min-w-0"):
                        with tag.div(
                            classes="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-base-200 bg-base-200/40"
                        ):
                            with tag.span(
                                classes="icon-landmark text-[16px] text-base-content/80"
                            ):
                                pass
                        with tag.div(classes="flex flex-col gap-0.5 min-w-0"):
                            with tag.div(classes="flex items-center gap-2"):
                                with tag.span(classes="text-sm font-medium"):
                                    text("Razorpay")
                                _status_dot(
                                    "bg-success"
                                    if razorpay_configured
                                    else "bg-base-content/30",
                                    razorpay_mode,
                                )
                            with tag.span(
                                classes="truncate font-mono text-xs text-base-content/50"
                            ):
                                text(
                                    f"{razorpay_key_id[:16]}… · Bank (T+2)"
                                    if razorpay_configured
                                    else "Not configured"
                                )
                    with tag.a(
                        href=gateways_url,
                        classes="shrink-0 text-xs text-base-content/60 hover:text-base-content",
                    ):
                        text("Manage →" if razorpay_configured else "Configure →")

                # Stripe
                with tag.div(
                    classes="flex items-center justify-between gap-4 rounded-2xl border border-base-200 bg-base-100 px-5 py-4"
                ):
                    with tag.div(classes="flex items-center gap-3.5 min-w-0"):
                        with tag.div(
                            classes="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-base-200 bg-base-200/40"
                        ):
                            with tag.span(
                                classes="icon-credit-card text-[16px] text-base-content/80"
                            ):
                                pass
                        with tag.div(classes="flex flex-col gap-0.5 min-w-0"):
                            with tag.div(classes="flex items-center gap-2"):
                                with tag.span(classes="text-sm font-medium"):
                                    text("Stripe")
                                _status_dot(
                                    "bg-success"
                                    if stripe_info.configured and not stripe_info.error
                                    else "bg-warning"
                                    if stripe_info.configured
                                    else "bg-base-content/30",
                                    stripe_info.mode,
                                )
                            with tag.span(
                                classes="truncate font-mono text-xs text-base-content/50"
                            ):
                                if stripe_info.configured and stripe_info.account_id:
                                    bal_txt = ""
                                    if stripe_info.available_balances:
                                        c, a = stripe_info.available_balances[0]
                                        bal_txt = f" · {formatters.currency(a, c)}"
                                    text(f"{stripe_info.account_id}{bal_txt}")
                                elif stripe_info.configured and stripe_info.error:
                                    text("Check API key")
                                else:
                                    text("Disabled · Optional")
                    with tag.a(
                        href=gateways_url,
                        classes="shrink-0 text-xs text-base-content/60 hover:text-base-content",
                    ):
                        text("Manage →" if stripe_info.configured else "Configure →")

            # Breakdown Tables (2 Columns)
            with tag.div(classes="grid grid-cols-1 gap-5 lg:grid-cols-2"):
                # By Fee Type
                with tag.div(
                    classes="rounded-2xl border border-base-200 bg-base-100 overflow-hidden"
                ):
                    with tag.div(classes="border-b border-base-200 px-5 py-3.5"):
                        with tag.h2(classes="text-sm font-medium"):
                            text("By Fee Type")
                    with tag.div(classes="overflow-x-auto"):
                        with tag.table(classes="table table-sm w-full"):
                            with tag.thead():
                                with tag.tr(
                                    classes="border-b border-base-200 text-[11px] uppercase tracking-wider text-base-content/40"
                                ):
                                    with tag.th(classes="font-medium pl-5"):
                                        text("Category")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Count")
                                    with tag.th(classes="font-medium text-right pr-5"):
                                        text("Net")
                            with tag.tbody():
                                if not fee_rows:
                                    with tag.tr():
                                        with tag.td(
                                            colspan="3",
                                            classes="py-10 text-center text-xs text-base-content/40",
                                        ):
                                            text("No commission entries yet.")
                                for row in fee_rows:
                                    with tag.tr(
                                        classes="border-b border-base-200/60 last:border-0"
                                    ):
                                        with tag.td(classes="pl-5 text-xs font-medium"):
                                            text(_fee_type_label(row.platform_fee_type))
                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/50"
                                        ):
                                            text(str(row.tx_count))
                                        with tag.td(
                                            classes="pr-5 text-right font-mono text-xs font-medium"
                                        ):
                                            text(
                                                formatters.currency(
                                                    int(row.net_amount), "usd"
                                                )
                                            )

                # By Gateway
                with tag.div(
                    classes="rounded-2xl border border-base-200 bg-base-100 overflow-hidden"
                ):
                    with tag.div(classes="border-b border-base-200 px-5 py-3.5"):
                        with tag.h2(classes="text-sm font-medium"):
                            text("By Gateway")
                    with tag.div(classes="overflow-x-auto"):
                        with tag.table(classes="table table-sm w-full"):
                            with tag.thead():
                                with tag.tr(
                                    classes="border-b border-base-200 text-[11px] uppercase tracking-wider text-base-content/40"
                                ):
                                    with tag.th(classes="font-medium pl-5"):
                                        text("Gateway")
                                    with tag.th(classes="font-medium"):
                                        text("Currency")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Count")
                                    with tag.th(classes="font-medium text-right pr-5"):
                                        text("Volume")
                            with tag.tbody():
                                if not gmv_rows:
                                    with tag.tr():
                                        with tag.td(
                                            colspan="4",
                                            classes="py-10 text-center text-xs text-base-content/40",
                                        ):
                                            text("No captured payments yet.")
                                for row in gmv_rows:
                                    curr = str(row.currency or "usd")
                                    with tag.tr(
                                        classes="border-b border-base-200/60 last:border-0"
                                    ):
                                        with tag.td(classes="pl-5 text-xs font-medium"):
                                            text(_processor_label(row.processor))
                                        with tag.td(
                                            classes="font-mono text-xs uppercase text-base-content/50"
                                        ):
                                            text(curr)
                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/50"
                                        ):
                                            text(str(row.tx_count))
                                        with tag.td(
                                            classes="pr-5 text-right font-mono text-xs font-medium"
                                        ):
                                            text(
                                                formatters.currency(
                                                    int(row.gmv_amount), curr
                                                )
                                            )

            # Top Sellers
            with tag.div(
                classes="rounded-2xl border border-base-200 bg-base-100 overflow-hidden"
            ):
                with tag.div(
                    classes="flex items-center justify-between border-b border-base-200 px-5 py-3.5"
                ):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Top Sellers")
                    with tag.span(classes="text-xs text-base-content/40"):
                        text(f"{len(seller_rows)} active")

                with tag.div(classes="overflow-x-auto"):
                    with tag.table(classes="table table-sm w-full"):
                        with tag.thead():
                            with tag.tr(
                                classes="border-b border-base-200 text-[11px] uppercase tracking-wider text-base-content/40"
                            ):
                                with tag.th(classes="font-medium pl-5 w-[34%]"):
                                    text("Seller")
                                with tag.th(classes="font-medium w-[22%]"):
                                    text("Fee Rate")
                                with tag.th(classes="font-medium text-right w-[12%]"):
                                    text("Entries")
                                with tag.th(classes="font-medium text-right w-[16%]"):
                                    text("Gross")
                                with tag.th(classes="font-medium text-right pr-5 w-[16%]"):
                                    text("Net Commission")
                        with tag.tbody():
                            if not seller_rows:
                                with tag.tr():
                                    with tag.td(
                                        colspan="5",
                                        classes="py-10 text-center text-xs text-base-content/40",
                                    ):
                                        text("No seller commissions yet.")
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

                                with tag.tr(
                                    classes="border-b border-base-200/60 last:border-0"
                                ):
                                    with tag.td(classes="pl-5"):
                                        if primary_org is not None:
                                            with tag.a(
                                                href=str(
                                                    request.url_for(
                                                        "organizations:detail",
                                                        organization_id=primary_org.id,
                                                    )
                                                ),
                                                classes="text-xs font-medium hover:underline",
                                            ):
                                                text(primary_org.name)
                                        else:
                                            with tag.span(
                                                classes="font-mono text-xs text-base-content/50"
                                            ):
                                                text(str(row.account_id))
                                    with tag.td():
                                        with tag.div(
                                            classes="flex items-center gap-2"
                                        ):
                                            with tag.span(classes="font-mono text-xs"):
                                                text(rate_label)
                                            if is_custom:
                                                with tag.span(
                                                    classes="rounded-md bg-base-200 px-1.5 py-0.5 text-[10px] font-medium text-base-content/70"
                                                ):
                                                    text("Custom")
                                    with tag.td(
                                        classes="text-right font-mono text-xs text-base-content/50"
                                    ):
                                        text(str(row.tx_count))
                                    with tag.td(classes="text-right font-mono text-xs"):
                                        text(
                                            formatters.currency(
                                                int(row.gross_commission), "usd"
                                            )
                                        )
                                    with tag.td(
                                        classes="pr-5 text-right font-mono text-xs font-medium"
                                    ):
                                        text(
                                            formatters.currency(
                                                int(row.net_commission), "usd"
                                            )
                                        )
