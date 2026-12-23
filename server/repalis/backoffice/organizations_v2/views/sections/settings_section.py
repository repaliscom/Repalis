"""Settings section with organization configuration."""

import contextlib
from collections.abc import Generator

from babel.dates import format_timedelta
from fastapi import Request
from tagflow import tag, text

from repalis.models import Organization
from repalis.models.organization import CAPABILITY_METADATA, STATUS_CAPABILITIES

from .... import formatters
from ....components import card


class SettingsSection:
    """Render the settings section grouped into clean executive cards."""

    def __init__(self, organization: Organization):
        self.org = organization

    @staticmethod
    def _edit_link(url: str, label: str = "Edit") -> None:
        with tag.button(
            type="button",
            classes="text-xs text-base-content/55 transition-colors hover:text-base-content cursor-pointer",
            hx_get=url,
            hx_target="#modal",
        ):
            text(label)

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        """Render the settings section."""
        invoice_numbering = self.org.order_settings.get(
            "invoice_numbering", "organization"
        )
        numbering_label = (
            "Organization-wide"
            if invoice_numbering == "organization"
            else "Per-customer"
        )
        require_3ds = self.org.checkout_require_3ds

        with tag.div(classes="flex flex-col gap-5"):
            # 1. General & Billing Configuration (unified hairline sheet)
            with card(bordered=True):
                with tag.h2(classes="text-sm font-medium mb-2"):
                    text("Configuration")

                with tag.div(classes="divide-y divide-base-200/60 text-xs"):
                    # Basic
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-base-content/50"):
                                text("Identity & Invoice Prefix")
                            with tag.span(classes="font-mono text-base-content/90"):
                                text(
                                    f"{self.org.name} · {self.org.slug} · {self.org.customer_invoice_prefix}"
                                )
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit", organization_id=self.org.id
                                )
                            )
                        )

                    # Orders
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-base-content/50"):
                                text("Invoice Numbering")
                            with tag.span(classes="text-base-content/90"):
                                text(numbering_label)
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_order_settings",
                                    organization_id=self.org.id,
                                )
                            )
                        )

                    # Checkout 3DS
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-base-content/50"):
                                text("Checkout 3DS Enforcement")
                            with tag.span(
                                classes="inline-flex items-center gap-1.5 text-base-content/90"
                            ):
                                dot = (
                                    "bg-success"
                                    if require_3ds
                                    else "bg-base-content/30"
                                )
                                with tag.span(
                                    classes=f"h-1.5 w-1.5 rounded-full {dot}"
                                ):
                                    pass
                                text("Enabled" if require_3ds else "Disabled")
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_checkout_settings",
                                    organization_id=self.org.id,
                                )
                            )
                        )

                    # Disputes (conditional)
                    if self.org.feature_settings.get("disputes_enabled", False):
                        threshold = self.org.dispute_auto_accept_below_amount
                        if threshold is None:
                            dispute_val = "Off"
                        elif not self.org.is_dispute_auto_accept_enabled:
                            dispute_val = (
                                f"{formatters.currency(threshold, 'usd')} (flag off)"
                            )
                        else:
                            dispute_val = formatters.currency(threshold, "usd")
                        with tag.div(
                            classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                        ):
                            with tag.div(classes="flex flex-col gap-0.5"):
                                with tag.span(classes="text-base-content/50"):
                                    text("Dispute Auto-Accept Threshold")
                                with tag.span(classes="font-mono text-base-content/90"):
                                    text(dispute_val)

                    # Catalog Limits
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-base-content/50"):
                                text("Catalog Limits")
                            with tag.span(classes="font-mono text-base-content/90"):
                                text(
                                    f"{self.org.products_limit} products · {self.org.benefits_limit} benefits"
                                )
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_catalog_limits",
                                    organization_id=self.org.id,
                                )
                            )
                        )

                    # Rate Limit Group
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-base-content/50"):
                                text("Rate Limit Group")
                            with tag.span(classes="text-base-content/90"):
                                text(self.org.rate_limit_group.value.title())
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_rate_limit_group",
                                    organization_id=self.org.id,
                                )
                            )
                        )

                    # Payout Transaction Delay
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    ):
                        with tag.div(classes="flex flex-col gap-0.5"):
                            with tag.span(classes="text-base-content/50"):
                                text("Payout Transaction Delay")
                            with tag.span(classes="font-mono text-base-content/90"):
                                text(
                                    format_timedelta(
                                        self.org.account.payout_transaction_delay
                                    )
                                )
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_account_settings",
                                    organization_id=self.org.id,
                                )
                            )
                        )

            # 2. Capabilities Card
            with card(bordered=True):
                with tag.h2(classes="text-sm font-medium mb-2"):
                    text("Capabilities")

                current_caps = self.org.capabilities
                status_defaults = STATUS_CAPABILITIES[self.org.status]

                with tag.div(classes="divide-y divide-base-200/60"):
                    for capability_key, (
                        label,
                        description,
                    ) in CAPABILITY_METADATA.items():
                        enabled = current_caps[capability_key]
                        default_value = status_defaults[capability_key]
                        is_overridden = enabled != default_value
                        target_value = not enabled
                        modal_url = str(
                            request.url_for(
                                "organizations:set_capability",
                                organization_id=self.org.id,
                                capability=capability_key,
                            ).include_query_params(
                                value="true" if target_value else "false"
                            )
                        )

                        with tag.div(
                            classes="flex items-center justify-between gap-4 py-3"
                        ):
                            with tag.div(classes="min-w-0 flex-1"):
                                with tag.div(classes="flex items-center gap-2"):
                                    dot = (
                                        "bg-success"
                                        if enabled
                                        else "bg-base-content/30"
                                    )
                                    with tag.span(
                                        classes=f"h-1.5 w-1.5 rounded-full {dot}"
                                    ):
                                        pass
                                    with tag.span(classes="text-xs font-medium"):
                                        text(label)
                                    if is_overridden:
                                        with tag.span(
                                            classes="rounded-md bg-base-200 px-1.5 py-0.5 text-[10px] text-base-content/60"
                                        ):
                                            text("overridden")
                                with tag.p(
                                    classes="mt-0.5 text-[11px] text-base-content/50"
                                ):
                                    text(description)

                            toggle_cls = (
                                "btn btn-sm btn-ghost h-7 rounded-lg border border-base-200 px-2.5 text-xs font-normal text-base-content/75 hover:bg-base-200/60"
                                if enabled
                                else "btn btn-sm btn-ghost h-7 rounded-lg border border-base-200 px-2.5 text-xs font-normal text-base-content/75 hover:bg-base-200/60"
                            )
                            with tag.button(
                                type="button",
                                classes=toggle_cls,
                                hx_get=modal_url,
                                hx_target="#modal",
                            ):
                                text("Disable" if enabled else "Enable")

            # 3. Feature Flags Card
            with card(bordered=True):
                with tag.div(classes="mb-3 flex items-center justify-between"):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Feature Flags")
                    self._edit_link(
                        str(
                            request.url_for(
                                "organizations:edit_features",
                                organization_id=self.org.id,
                            )
                        )
                    )

                from repalis.organization.schemas import OrganizationFeatureSettings

                feature_settings = self.org.feature_settings or {}
                if feature_settings:
                    with tag.div(
                        classes="grid grid-cols-1 gap-2 sm:grid-cols-2"
                    ):
                        for (
                            field_name,
                            field_info,
                        ) in OrganizationFeatureSettings.model_fields.items():
                            if field_info.annotation is not bool:
                                continue
                            enabled = feature_settings.get(field_name, False)
                            label = field_name.replace("_", " ").title()
                            dot = (
                                "bg-success" if enabled else "bg-base-content/30"
                            )
                            with tag.div(
                                classes="flex items-center justify-between rounded-xl border border-base-200/60 bg-base-200/15 px-3 py-2 text-xs"
                            ):
                                with tag.span(
                                    classes="flex items-center gap-2 text-base-content/80"
                                ):
                                    with tag.span(
                                        classes=f"h-1.5 w-1.5 rounded-full {dot}"
                                    ):
                                        pass
                                    text(label)
                                with tag.span(
                                    classes="text-[11px] text-base-content/45"
                                ):
                                    text("On" if enabled else "Off")
                else:
                    with tag.p(classes="py-3 text-xs text-base-content/45"):
                        text("No feature flags configured.")

            # 4. Organization Details & Socials Card
            with card(bordered=True):
                with tag.div(classes="mb-4 flex items-center justify-between"):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Organization Details")
                    with tag.div(classes="flex items-center gap-4"):
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_details",
                                    organization_id=self.org.id,
                                )
                            ),
                            "Edit Details",
                        )
                        self._edit_link(
                            str(
                                request.url_for(
                                    "organizations:edit_socials",
                                    organization_id=self.org.id,
                                )
                            ),
                            "Edit Socials",
                        )

                with tag.div(classes="space-y-4 text-xs"):
                    with tag.div(classes="grid grid-cols-1 gap-4 sm:grid-cols-2"):
                        with tag.div():
                            with tag.div(
                                classes="mb-1 text-[11px] uppercase tracking-wider text-base-content/45"
                            ):
                                text("Website")
                            if self.org.website:
                                with tag.a(
                                    href=str(self.org.website),
                                    target="_blank",
                                    rel="noopener noreferrer",
                                    classes="text-base-content/90 hover:underline break-all",
                                ):
                                    text(str(self.org.website))
                            else:
                                with tag.span(classes="text-base-content/35"):
                                    text("Not set")

                        with tag.div():
                            with tag.div(
                                classes="mb-1 text-[11px] uppercase tracking-wider text-base-content/45"
                            ):
                                text("Email")
                            with tag.span(classes="font-mono text-base-content/85"):
                                text(self.org.email or "Not set")

                    if hasattr(self.org, "details") and self.org.details:
                        details = self.org.details

                        for key, label in (
                            ("about", "About"),
                            ("product_description", "Product Description"),
                            ("intended_use", "Intended Use"),
                        ):
                            if details.get(key):
                                with tag.div():
                                    with tag.div(
                                        classes="mb-1 text-[11px] uppercase tracking-wider text-base-content/45"
                                    ):
                                        text(label)
                                    with tag.div(
                                        classes="whitespace-pre-wrap leading-relaxed text-base-content/80"
                                    ):
                                        text(details[key])

                        for list_key, list_label in (
                            ("selling_categories", "Selling Categories"),
                            ("pricing_models", "Pricing Models"),
                        ):
                            items = details.get(list_key) or []
                            if items:
                                with tag.div():
                                    with tag.div(
                                        classes="mb-1.5 text-[11px] uppercase tracking-wider text-base-content/45"
                                    ):
                                        text(list_label)
                                    with tag.div(classes="flex flex-wrap gap-1.5"):
                                        for item in items:
                                            with tag.span(
                                                classes="rounded-md border border-base-200 bg-base-200/30 px-2 py-0.5 text-[11px] text-base-content/80"
                                            ):
                                                text(str(item))

                    socials = self.org.socials or []
                    if socials:
                        with tag.div(
                            classes="border-t border-base-200/60 pt-3.5"
                        ):
                            with tag.div(
                                classes="mb-2 text-[11px] uppercase tracking-wider text-base-content/45"
                            ):
                                text("Socials")
                            with tag.div(classes="divide-y divide-base-200/60"):
                                for social in socials:
                                    platform = social.get("platform", "").title()
                                    url = social.get("url", "")
                                    if platform and url:
                                        with tag.div(
                                            classes="flex items-center justify-between py-2"
                                        ):
                                            with tag.span(
                                                classes="text-base-content/60 capitalize"
                                            ):
                                                text(platform)
                                            with tag.a(
                                                href=url,
                                                target="_blank",
                                                rel="noopener noreferrer",
                                                classes="truncate max-w-xs font-mono text-base-content/85 hover:underline",
                                            ):
                                                text(url)

            # 5. Danger Zone Card
            with card(bordered=True, classes="border-error/25 bg-error/[0.03]"):
                with tag.div(
                    classes="flex flex-wrap items-center justify-between gap-4"
                ):
                    with tag.div(classes="flex flex-col gap-0.5"):
                        with tag.h2(classes="text-sm font-medium text-error"):
                            text("Delete Organization")
                        with tag.p(classes="text-xs text-base-content/55"):
                            text(
                                "Permanently delete this organization and all associated data."
                            )
                    with tag.button(
                        type="button",
                        classes="btn btn-sm btn-ghost h-8 rounded-lg border border-error/30 px-3.5 text-xs font-normal text-error hover:border-error/50 hover:bg-error/10",
                        hx_get=str(
                            request.url_for(
                                "organizations:delete_dialog",
                                organization_id=self.org.id,
                            )
                        ),
                        hx_target="#modal",
                    ):
                        text("Delete")

            yield


__all__ = ["SettingsSection"]
