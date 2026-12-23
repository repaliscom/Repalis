"""Account section showing the pure Account entity (financial: fees, credits, balance)."""

import contextlib
from collections.abc import Generator, Sequence
from datetime import UTC, datetime

from babel.dates import format_timedelta
from fastapi import Request
from sqlalchemy import inspect as sa_inspect
from tagflow import tag, text

from repalis.config import settings
from repalis.models import AccountCredit, Organization

from ....components import card


def _get_credit_status(credit: AccountCredit) -> tuple[str, str]:
    """Get status label and badge class for a credit."""
    now = datetime.now(UTC)

    if credit.revoked_at is not None:
        return ("Revoked", "badge-error")
    if credit.expires_at is not None and credit.expires_at <= now:
        return ("Expired", "badge-warning")
    if credit.remaining <= 0:
        return ("Exhausted", "badge-ghost")
    return ("Active", "badge-success")


def _format_cents(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _format_date(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    return dt.strftime("%Y-%m-%d %H:%M")


class AccountSection:
    """Render the account section showing the pure Account entity."""

    def __init__(
        self,
        organization: Organization,
        credits: Sequence[AccountCredit] | None = None,
    ):
        self.org = organization
        self.credits = credits or []
        self.available_balance = self.org.account.credit_balance

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        """Render the account section."""
        account = self.org.account
        basis_points, fixed_cents, subscription_basis_points = account.platform_fee
        standard_fees = (
            settings.PLATFORM_FEE_BASIS_POINTS,
            settings.PLATFORM_FEE_FIXED,
            settings.PLATFORM_SUBSCRIPTION_FEE_BASIS_POINTS,
        )
        early_access_fees = (
            settings.PLATFORM_FEE_BASIS_POINTS_EARLY_ACCESS,
            settings.PLATFORM_FEE_FIXED_EARLY_ACCESS,
            settings.PLATFORM_SUBSCRIPTION_FEE_BASIS_POINTS_EARLY_ACCESS,
        )

        state = sa_inspect(self.org)
        assigned_plan = (
            self.org.platform_plan if "platform_plan" not in state.unloaded else None
        )
        if account.platform_fee_overridden:
            plan_label = (
                assigned_plan.name if assigned_plan is not None else "Custom"
            )
            plan_tag = "Override"
        elif assigned_plan is not None:
            plan_label = assigned_plan.name
            plan_tag = "Hidden" if assigned_plan.is_custom else None
        elif account.platform_fee == early_access_fees:
            plan_label = "Early Member"
            plan_tag = None
        elif account.platform_fee != standard_fees:
            plan_label = "Custom"
            plan_tag = None
        else:
            plan_label = "Default Free"
            plan_tag = None

        with tag.div(classes="flex flex-col gap-5"):
            # Account & Commission Card
            with card(bordered=True):
                with tag.div(
                    classes="mb-5 flex flex-wrap items-center justify-between gap-3"
                ):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Account & Fees")
                    with tag.div(classes="flex flex-wrap items-center gap-2"):
                        with tag.button(
                            type="button",
                            classes="btn btn-sm h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/85 hover:bg-base-200/60",
                            hx_get=str(
                                request.url_for(
                                    "organizations:assign_plan",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        ):
                            text("Assign Plan")
                        with tag.button(
                            type="button",
                            classes="btn btn-sm h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/85 hover:bg-base-200/60",
                            hx_get=str(
                                request.url_for(
                                    "organizations:edit_fees",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        ):
                            text("Edit Fees")
                        with tag.a(
                            href=f"{request.url_for('payouts:list')}?query={account.id}",
                            classes="btn btn-sm btn-ghost h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/75 hover:bg-base-200/60",
                        ):
                            text("Payouts")
                            with tag.span(
                                classes="icon-arrow-right text-[12px] opacity-60"
                            ):
                                pass

                # 3-Tile Financial Summary Strip
                with tag.div(classes="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-3"):
                    with tag.div(
                        classes="rounded-xl border border-base-200/70 bg-base-200/20 px-4 py-3"
                    ):
                        with tag.div(classes="text-[11px] text-base-content/50 mb-1"):
                            text("Assigned Plan")
                        with tag.div(classes="flex items-center gap-2"):
                            with tag.span(classes="text-sm font-medium"):
                                text(plan_label)
                            if plan_tag:
                                with tag.span(
                                    classes="rounded-md border border-warning/30 bg-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-warning"
                                ):
                                    text(plan_tag)

                    with tag.div(
                        classes="rounded-xl border border-base-200/70 bg-base-200/20 px-4 py-3"
                    ):
                        with tag.div(classes="text-[11px] text-base-content/50 mb-1"):
                            text("Platform Fee")
                        with tag.div(
                            classes="font-mono text-sm font-medium tabular-nums"
                        ):
                            text(
                                f"{basis_points / 100:.2f}% + {_format_cents(fixed_cents)}"
                            )

                    with tag.div(
                        classes="rounded-xl border border-base-200/70 bg-base-200/20 px-4 py-3"
                    ):
                        with tag.div(classes="text-[11px] text-base-content/50 mb-1"):
                            text("Subscription Fee")
                        with tag.div(
                            classes="font-mono text-sm font-medium tabular-nums"
                        ):
                            text(f"{subscription_basis_points / 100:.2f}%")

                # Clean Hairline Details
                with tag.dl(classes="divide-y divide-base-200/60 text-xs"):
                    with tag.div(
                        classes="flex items-center justify-between gap-4 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50"):
                            text("Account ID")
                        with tag.dd(classes="truncate font-mono text-base-content/80"):
                            text(str(account.id))

                    with tag.div(
                        classes="flex items-center justify-between gap-4 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50"):
                            text("Currency")
                        with tag.dd(
                            classes="font-mono uppercase text-base-content/85"
                        ):
                            text(account.currency or "N/A")

                    with tag.div(
                        classes="flex items-center justify-between gap-4 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50"):
                            text("Processor Fees Applicable")
                        with tag.dd(classes="inline-flex items-center gap-1.5"):
                            dot_cls = (
                                "bg-success"
                                if account.processor_fees_applicable
                                else "bg-base-content/30"
                            )
                            with tag.span(
                                classes=f"h-1.5 w-1.5 rounded-full {dot_cls}"
                            ):
                                pass
                            with tag.span(classes="text-base-content/85"):
                                text(
                                    "Yes"
                                    if account.processor_fees_applicable
                                    else "No"
                                )

                    with tag.div(
                        classes="flex items-center justify-between gap-4 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50"):
                            text("Payout Transaction Delay")
                        with tag.dd(classes="font-mono text-base-content/85"):
                            text(format_timedelta(account.payout_transaction_delay))

            # Fee Credits Card
            with card(bordered=True):
                with tag.div(classes="mb-4 flex items-center justify-between gap-3"):
                    with tag.div(classes="flex items-center gap-3"):
                        with tag.h2(classes="text-sm font-medium"):
                            text("Fee Credits")
                        with tag.span(
                            classes="rounded-md border border-base-200 bg-base-200/30 px-2 py-0.5 font-mono text-xs font-medium text-success tabular-nums"
                        ):
                            text(f"{_format_cents(self.available_balance)} available")

                    with tag.button(
                        type="button",
                        classes="btn btn-sm btn-primary h-8 rounded-lg px-3 text-xs font-medium",
                        hx_get=str(
                            request.url_for(
                                "organizations:grant_credit",
                                organization_id=self.org.id,
                            )
                        ),
                        hx_target="#modal",
                    ):
                        text("Grant Credit")

                if self.credits:
                    with tag.div(
                        classes="overflow-x-auto rounded-xl border border-base-200/70"
                    ):
                        with tag.table(classes="table table-sm w-full"):
                            with tag.thead():
                                with tag.tr(
                                    classes="border-b border-base-200/70 text-[11px] uppercase tracking-wider text-base-content/45"
                                ):
                                    with tag.th(classes="font-medium pl-4"):
                                        text("Status")
                                    with tag.th(classes="font-medium"):
                                        text("Title")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Amount")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Used")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Remaining")
                                    with tag.th(classes="font-medium"):
                                        text("Granted")
                                    with tag.th(classes="font-medium"):
                                        text("Expires")
                                    with tag.th(classes="font-medium text-right pr-4"):
                                        text("")
                            with tag.tbody():
                                for credit in self.credits:
                                    status_label, badge_class = _get_credit_status(
                                        credit
                                    )
                                    with tag.tr(
                                        classes="border-b border-base-200/60 last:border-0"
                                    ):
                                        with tag.td(classes="pl-4"):
                                            with tag.span(
                                                classes=f"badge badge-xs {badge_class}"
                                            ):
                                                text(status_label)
                                        with tag.td(classes="text-xs font-medium"):
                                            text(credit.title)
                                        with tag.td(
                                            classes="text-right font-mono text-xs tabular-nums"
                                        ):
                                            text(_format_cents(credit.amount))
                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/60 tabular-nums"
                                        ):
                                            text(_format_cents(credit.used))
                                        with tag.td(
                                            classes="text-right font-mono text-xs font-medium tabular-nums"
                                        ):
                                            text(_format_cents(credit.remaining))
                                        with tag.td(
                                            classes="font-mono text-[11px] text-base-content/55"
                                        ):
                                            text(_format_date(credit.granted_at))
                                        with tag.td(
                                            classes="font-mono text-[11px] text-base-content/55"
                                        ):
                                            text(_format_date(credit.expires_at))
                                        with tag.td(classes="pr-4 text-right"):
                                            if status_label == "Active":
                                                with tag.button(
                                                    type="button",
                                                    classes="text-xs text-error/80 hover:text-error cursor-pointer",
                                                    hx_get=str(
                                                        request.url_for(
                                                            "organizations:revoke_credit",
                                                            organization_id=self.org.id,
                                                            credit_id=credit.id,
                                                        )
                                                    ),
                                                    hx_target="#modal",
                                                ):
                                                    text("Revoke")
                                            else:
                                                with tag.span(
                                                    classes="text-base-content/30"
                                                ):
                                                    text("—")

                                    if credit.notes:
                                        with tag.tr(
                                            classes="border-b border-base-200/60 bg-base-200/20"
                                        ):
                                            with tag.td(
                                                colspan="8",
                                                classes="pl-4 py-2 text-[11px] text-base-content/55",
                                            ):
                                                text(f"Note: {credit.notes}")
                else:
                    with tag.div(
                        classes="py-6 text-center text-xs text-base-content/45"
                    ):
                        text("No credits granted yet.")

            yield
