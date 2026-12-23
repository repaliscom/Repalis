"""Payout account section showing the PayoutAccount entity (payment processor details)."""

import contextlib
from collections.abc import Generator

from fastapi import Request
from tagflow import tag, text

from repalis.enums import PayoutAccountType
from repalis.models import Organization

from ....components import card


class PayoutAccountSection:
    """Render the payout account section showing the PayoutAccount entity."""

    def __init__(self, organization: Organization):
        self.org = organization

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        """Render the payout account section."""
        with tag.div(classes="flex flex-col gap-5"):
            with card(bordered=True):
                if self.org.payout_account:
                    payout_account = self.org.payout_account
                    is_stripe = (
                        payout_account.type == PayoutAccountType.stripe
                        and bool(payout_account.stripe_id)
                    )

                    with tag.div(
                        classes="mb-5 flex flex-wrap items-center justify-between gap-3"
                    ):
                        with tag.div(classes="flex items-center gap-2.5"):
                            with tag.h2(classes="text-sm font-medium"):
                                text("Payout Account")
                            with tag.span(
                                classes="rounded-md bg-base-200 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-base-content/75"
                            ):
                                text(
                                    "Stripe"
                                    if payout_account.type == PayoutAccountType.stripe
                                    else payout_account.type.get_display_name()
                                )

                        with tag.div(classes="flex flex-wrap items-center gap-2"):
                            if is_stripe:
                                with tag.a(
                                    href=f"https://dashboard.stripe.com/connect/accounts/{payout_account.stripe_id}",
                                    target="_blank",
                                    classes="btn btn-sm h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/80 hover:bg-base-200/60",
                                ):
                                    text("Stripe")
                                    with tag.span(
                                        classes="icon-arrow-up-right text-[12px] opacity-60"
                                    ):
                                        pass
                                with tag.button(
                                    type="button",
                                    classes="btn btn-sm h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/80 hover:bg-base-200/60",
                                    hx_post=str(
                                        request.url_for(
                                            "organizations:resync_stripe_account",
                                            organization_id=self.org.id,
                                        )
                                    ),
                                    hx_confirm="Resync this Stripe account from Stripe's API?",
                                ):
                                    text("Resync")

                            with tag.button(
                                type="button",
                                classes="btn btn-sm btn-ghost h-8 rounded-lg border border-error/25 bg-base-100 px-3 text-xs font-normal text-error/90 hover:border-error/45 hover:bg-error/10",
                                hx_get=str(
                                    request.url_for(
                                        "organizations:delete_payout_account",
                                        organization_id=self.org.id,
                                    )
                                ),
                                hx_target="#modal",
                            ):
                                text("Delete")

                    if is_stripe:
                        with tag.div(classes="mb-5 grid grid-cols-1 gap-2.5 sm:grid-cols-3"):
                            for label, value in (
                                (
                                    "Details Submitted",
                                    payout_account.is_details_submitted,
                                ),
                                ("Charges Enabled", payout_account.is_charges_enabled),
                                ("Payouts Enabled", payout_account.is_payouts_enabled),
                            ):
                                with tag.div(
                                    classes="flex items-center justify-between rounded-xl border border-base-200/70 bg-base-200/20 px-3.5 py-2.5 text-xs"
                                ):
                                    with tag.span(classes="text-base-content/60"):
                                        text(label)
                                    with tag.span(
                                        classes="inline-flex items-center gap-1.5 font-medium"
                                    ):
                                        dot = "bg-success" if value else "bg-error/80"
                                        with tag.span(
                                            classes=f"h-1.5 w-1.5 rounded-full {dot}"
                                        ):
                                            pass
                                        text("Yes" if value else "No")

                    with tag.dl(classes="divide-y divide-base-200/60 text-xs"):
                        with tag.div(
                            classes="flex items-center justify-between gap-4 py-2.5"
                        ):
                            with tag.dt(classes="text-base-content/50"):
                                text("Country")
                            with tag.dd(
                                classes="font-mono uppercase text-base-content/85"
                            ):
                                text(payout_account.country or "N/A")

                        with tag.div(
                            classes="flex items-center justify-between gap-4 py-2.5"
                        ):
                            with tag.dt(classes="text-base-content/50"):
                                text("Currency")
                            with tag.dd(
                                classes="font-mono uppercase text-base-content/85"
                            ):
                                text(payout_account.currency or "N/A")

                        if payout_account.email:
                            with tag.div(
                                classes="flex items-center justify-between gap-4 py-2.5"
                            ):
                                with tag.dt(classes="text-base-content/50"):
                                    text("Email")
                                with tag.dd(classes="font-mono text-base-content/85"):
                                    text(payout_account.email)

                        if is_stripe:
                            with tag.div(
                                classes="flex items-center justify-between gap-4 py-2.5"
                            ):
                                with tag.dt(classes="text-base-content/50"):
                                    text("Stripe Account ID")
                                with tag.dd(classes="font-mono text-base-content/80"):
                                    text(str(payout_account.stripe_id))
                else:
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-4"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.h2(classes="text-sm font-medium"):
                                text("Payout Account")
                            with tag.p(classes="text-xs text-base-content/50"):
                                text("No payout account connected yet.")
                        with tag.button(
                            type="button",
                            classes="btn btn-sm btn-primary h-8 rounded-lg px-3.5 text-xs font-medium",
                            hx_get=str(
                                request.url_for(
                                    "organizations:setup_account",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        ):
                            text("Setup Manual Account")

            yield
