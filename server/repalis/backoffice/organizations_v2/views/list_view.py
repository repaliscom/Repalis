"""Enhanced organization list view with tabs and quick actions."""

import contextlib
import json
import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any, Literal

import pycountry
from fastapi import Request
from sqlalchemy import Select, func, select
from tagflow import tag, text

from repalis.models import Organization, PayoutAccount
from repalis.models.organization import (
    FIRST_REVIEW_THRESHOLD_CENTS,
    OrganizationStatus,
)
from repalis.postgres import AsyncSession

from ... import formatters
from ...components import (
    Tab,
    empty_state,
    status_badge,
    support_tier_badge,
    tab_nav,
)
from ..priority import Signals

FIRST_REVIEW_THRESHOLD_LABEL = formatters.currency(FIRST_REVIEW_THRESHOLD_CENTS, "usd")

# Shorter searches can't use the trigram indexes backing the name/slug/email
# `ILIKE` filters: pg_trgm extracts no trigram from a one- or two-character
# pattern, leaving a seq scan of the whole organizations table.
MIN_SEARCH_LENGTH = 3

DeletedFilter = Literal["exclude", "include", "only"]


def apply_deleted_filter[*Ts](stmt: Select[*Ts], deleted: DeletedFilter) -> Select[*Ts]:
    if deleted == "only":
        return stmt.where(Organization.deleted_at.is_not(None))
    if deleted == "exclude":
        return stmt.where(Organization.deleted_at.is_(None))
    return stmt


class OrganizationListView:
    """Render the enhanced organization list view."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_status_counts(
        self, deleted: DeletedFilter = "exclude"
    ) -> dict[OrganizationStatus, int]:
        """Get count of organizations by status for tab badges.

        ``count()`` rather than ``count(id)`` so Postgres can answer from the
        partial status index instead of scanning the organizations table.
        """
        stmt = select(
            Organization.status,
            func.count().label("count"),
        ).group_by(Organization.status)
        stmt = apply_deleted_filter(stmt, deleted)
        result = await self.session.execute(stmt)
        return {row.status: row.count for row in result}  # type: ignore[misc]

    async def get_distinct_countries(self) -> list[str]:
        """Get list of distinct countries across payout accounts."""
        stmt = select(PayoutAccount.country).distinct().order_by(PayoutAccount.country)
        result = await self.session.execute(stmt)
        return [row[0] for row in result.all()]

    def calculate_days_in_status(self, org: Organization) -> int:
        """Calculate how many days organization has been in current status."""
        if not org.status_updated_at:
            delta = datetime.now(UTC) - org.created_at
        else:
            delta = datetime.now(UTC) - org.status_updated_at
        return delta.days

    @contextlib.contextmanager
    def sortable_header(
        self,
        request: Request,
        label: str,
        sort_key: str,
        current_sort: str,
        current_direction: str,
        align: str = "left",
        status_param: str | None = None,
    ) -> Generator[None]:
        """Render a sortable table header with direction indicator."""
        is_active = current_sort == sort_key
        # Toggle direction: if currently ASC, next click is DESC
        next_direction = "desc" if (is_active and current_direction == "asc") else "asc"

        # Determine indicator
        if is_active:
            indicator = "↑" if current_direction == "asc" else "↓"
        else:
            indicator = "↕"

        align_class = {
            "left": "",
            "center": "text-center",
            "right": "text-right",
        }.get(align, "")

        # Build hx-vals with status filter if present
        hx_vals_dict = {"sort": sort_key, "direction": next_direction}
        if status_param is not None:
            hx_vals_dict["status"] = status_param

        hx_vals = json.dumps(hx_vals_dict)

        pad_left = " pl-5" if sort_key == "name" else ""
        with tag.th(
            classes=f"cursor-pointer select-none py-3 text-[11px] font-medium uppercase tracking-wider text-base-content/45 transition-colors hover:text-base-content {align_class}{pad_left}",
            **{
                "hx-get": str(request.url_for("organizations:list")),
                "hx-vals": hx_vals,
                "hx-target": "#org-list",
                "hx-include": "#filter-form",
                "hx-push-url": "true",
            },
        ):
            justify = {
                "left": "justify-start",
                "center": "justify-center",
                "right": "justify-end",
            }.get(align, "justify-start")

            with tag.div(classes=f"flex items-center gap-1 {justify}"):
                text(label)
                indicator_opacity = (
                    "opacity-90 text-base-content" if is_active else "opacity-25"
                )
                with tag.span(classes=f"text-[11px] {indicator_opacity}"):
                    text(indicator)

        yield

    def pagination_controls(
        self,
        request: Request,
        page: int,
        has_more: bool,
        current_sort: str,
        current_direction: str,
        status_param: str | None,
    ) -> None:
        """Render Previous/Next pagination buttons.

        Uses the limit+1 has_more detection so we never pay for a COUNT(*) just
        to render the page controls — works for tables of arbitrary size.
        """
        if page <= 1 and not has_more:
            return

        common_vals: dict[str, str | int] = {
            "sort": current_sort,
            "direction": current_direction,
        }
        if status_param is not None:
            common_vals["status"] = status_param

        def _nav_button(target_page: int, label: str, disabled: bool) -> None:
            if disabled:
                with tag.button(
                    type="button", classes="join-item btn btn-sm", disabled=True
                ):
                    text(label)
                return
            hx_vals = {**common_vals, "page": target_page}
            with tag.button(
                type="button",
                classes="join-item btn btn-sm",
                hx_get=str(request.url_for("organizations:list")),
                hx_vals=json.dumps(hx_vals),
                hx_include="#filter-form",
                hx_target="#org-list",
                hx_push_url="true",
            ):
                text(label)

        with tag.div(
            classes="flex items-center justify-between border-t border-base-200/70 px-5 py-3.5"
        ):
            with tag.div(classes="text-xs text-base-content/50"):
                text(f"Page {page}")
            with tag.div(classes="join"):
                _nav_button(page - 1, "← Previous", disabled=page <= 1)
                _nav_button(page + 1, "Next →", disabled=not has_more)

    @contextlib.contextmanager
    def organization_row(
        self,
        request: Request,
        org: Organization,
        *,
        signals: Signals | None = None,
        has_open_case: bool = False,
        awaiting_reply: bool = False,
        link_to_case: bool = False,
    ) -> Generator[None]:
        """Render a single organization row in the table.

        When ``signals`` is non-None the Review-tab Priority cell is rendered
        so the column count matches ``_render_org_list``'s Review-only header.
        """
        days_in_status = self.calculate_days_in_status(org)
        monogram = (org.name or org.slug or "?").strip()[:1].upper()

        detail_url = str(
            request.url_for("organizations:detail", organization_id=org.id)
        )
        if link_to_case:
            detail_url += "?section=support_case"

        with tag.tr(
            classes="group border-b border-base-200/60 last:border-0 transition-colors hover:bg-base-200/25"
        ):
            # Organization name, monogram, inline badges, and slug
            with tag.td(classes="py-3.5 pl-5 max-w-sm"):
                with tag.div(classes="flex items-center gap-3 min-w-0"):
                    with tag.a(
                        href=detail_url,
                        classes="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-base-200 bg-base-200/40 text-xs font-medium text-base-content/75 transition-colors group-hover:border-base-300",
                    ):
                        text(monogram)
                    with tag.div(classes="flex flex-col gap-0.5 min-w-0"):
                        with tag.div(classes="flex items-center gap-2 min-w-0"):
                            with tag.a(
                                href=detail_url,
                                classes="truncate max-w-[200px] text-sm font-medium text-base-content hover:underline",
                                title=org.name,
                            ):
                                text(org.name)
                            if org.is_first_review:
                                with tag.span(
                                    classes="rounded-md border border-warning/30 bg-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-warning shrink-0",
                                    title=(
                                        "First review — never reviewed before "
                                        f"or next review threshold is ≤ "
                                        f"{FIRST_REVIEW_THRESHOLD_LABEL}"
                                    ),
                                    **{"aria-label": "first review status"},
                                ):
                                    text("First Review")
                            else:
                                with status_badge(org.status):
                                    pass
                            if (
                                org.review
                                and org.review.appeal_submitted_at
                                and not org.review.appeal_reviewed_at
                            ):
                                with tag.span(
                                    classes="rounded-md border border-info/30 bg-info/10 px-1.5 py-0.5 text-[10px] font-medium text-info shrink-0"
                                ):
                                    text("Appeal")
                            if has_open_case:
                                with tag.span(
                                    classes="inline-flex items-center gap-1 rounded-md border border-warning/30 bg-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-warning shrink-0"
                                ):
                                    text("Case")
                                    if awaiting_reply:
                                        with tag.span(
                                            classes="h-1.5 w-1.5 rounded-full bg-warning",
                                            title="Awaiting reply",
                                        ):
                                            pass
                            support_tier_badge(org.support_tier, size="badge-xs")
                        with tag.div(
                            classes="truncate max-w-[220px] font-mono text-[11px] text-base-content/45",
                            title=org.slug,
                        ):
                            text(org.slug)

            # Priority — Review tab only
            if signals is not None:
                tooltip = (
                    f"Aging {signals.aging_pts:.0f} + "
                    f"Risk {signals.risk_pts:.0f} + "
                    f"Payments {signals.payment_pts:.0f} + "
                    f"Fast Mover {signals.fast_mover_pts:.0f} + "
                    f"Held Payouts {signals.held_payout_pts:.0f} + "
                    f"Support Tier {signals.support_tier_pts:.0f}"
                )
                with tag.td(classes="text-center font-mono text-xs font-medium"):
                    with tag.span(title=tooltip):
                        text(f"{signals.priority:.0f}")

            # Country
            with tag.td(classes="font-mono text-xs text-base-content/70"):
                if org.payout_account:
                    text(org.payout_account.country)
                else:
                    with tag.span(classes="text-base-content/30"):
                        text("—")

            # Created
            with tag.td(classes="font-mono text-xs text-base-content/55 tabular-nums"):
                days_old = (datetime.now(UTC) - org.created_at).days
                text(f"{days_old}d ago")

            # Days in status
            with tag.td(
                classes="text-center font-mono text-xs font-medium text-base-content/75 tabular-nums"
            ):
                text(f"{days_in_status}d")

            # Risk — hidden on Review tab
            if signals is None:
                with tag.td(classes="text-center font-mono text-xs tabular-nums"):
                    if org.review and org.review.risk_score is not None:
                        risk = org.review.risk_score
                        if risk >= 75:
                            color = "text-error font-medium"
                        elif risk >= 50:
                            color = "text-warning font-medium"
                        else:
                            color = "text-success/90"
                        with tag.span(classes=color):
                            text(str(risk))
                    else:
                        with tag.span(classes="text-base-content/30"):
                            text("—")

            # Total balance
            with tag.td(
                classes="text-right font-mono text-xs font-medium text-base-content/90 tabular-nums"
            ):
                if org.total_balance is not None:
                    text(f"${org.total_balance / 100:,.2f}")
                else:
                    with tag.span(classes="text-base-content/30"):
                        text("—")

            # Actions
            with tag.td(classes="pr-5 text-right"):
                with tag.a(
                    href=detail_url,
                    classes="inline-flex h-7 w-7 items-center justify-center rounded-lg text-base-content/40 transition-colors hover:bg-base-200 hover:text-base-content",
                    title=f"Open {org.name}",
                ):
                    with tag.span(classes="icon-arrow-right text-[14px]"):
                        pass

        yield

    def render_status_tabs(
        self,
        request: Request,
        status_filter: OrganizationStatus | None,
        status_counts: dict[OrganizationStatus, int] | None,
        selected_open_cases: bool,
        open_cases_count: int,
        lazy_counts_url: str | None = None,
    ) -> None:
        def count_of(status: OrganizationStatus) -> int | None:
            if status_counts is None:
                return None
            return status_counts.get(status, 0)

        tabs = [
            Tab(
                label="All",
                url=str(request.url_for("organizations:list")),
                active=status_filter is None and not selected_open_cases,
                # Mirror the default list, which hides denied/blocked/offboarded
                # orgs (they have their own tabs) — otherwise the count overstates
                # the rows.
                count=(
                    sum(
                        count
                        for status, count in status_counts.items()
                        if status
                        not in (
                            OrganizationStatus.DENIED,
                            OrganizationStatus.BLOCKED,
                            OrganizationStatus.OFFBOARDED,
                        )
                    )
                    if status_counts is not None
                    else None
                ),
                loading=status_counts is None,
            ),
            Tab(
                label="Active",
                url=str(request.url_for("organizations:list")) + "?status=active",
                active=status_filter == OrganizationStatus.ACTIVE,
                count=count_of(OrganizationStatus.ACTIVE),
                loading=status_counts is None,
                badge_variant="success",
            ),
            Tab(
                label="Review",
                url=str(request.url_for("organizations:list")) + "?status=review",
                active=status_filter == OrganizationStatus.REVIEW,
                count=count_of(OrganizationStatus.REVIEW),
                loading=status_counts is None,
                badge_variant="warning",
            ),
            Tab(
                label="Snoozed",
                url=str(request.url_for("organizations:list")) + "?status=snoozed",
                active=status_filter == OrganizationStatus.SNOOZED,
                count=count_of(OrganizationStatus.SNOOZED),
                loading=status_counts is None,
                badge_variant="warning",
            ),
            Tab(
                label="Offboarding",
                url=str(request.url_for("organizations:list")) + "?status=offboarding",
                active=status_filter == OrganizationStatus.OFFBOARDING,
                count=count_of(OrganizationStatus.OFFBOARDING),
                loading=status_counts is None,
                badge_variant="warning",
            ),
            Tab(
                label="Offboarded",
                url=str(request.url_for("organizations:list")) + "?status=offboarded",
                active=status_filter == OrganizationStatus.OFFBOARDED,
                count=count_of(OrganizationStatus.OFFBOARDED),
                loading=status_counts is None,
                badge_variant="error",
            ),
            Tab(
                label="Denied",
                url=str(request.url_for("organizations:list")) + "?status=denied",
                active=status_filter == OrganizationStatus.DENIED,
                count=count_of(OrganizationStatus.DENIED),
                loading=status_counts is None,
                badge_variant="error",
            ),
            Tab(
                label="Blocked",
                url=str(request.url_for("organizations:list")) + "?status=blocked",
                active=status_filter == OrganizationStatus.BLOCKED,
                count=count_of(OrganizationStatus.BLOCKED),
                loading=status_counts is None,
                badge_variant="error",
            ),
            # Pushed to the right — a separate dimension from the status tabs.
            Tab(
                label="Open cases",
                url=str(request.url_for("organizations:list")) + "?status=open_cases",
                active=selected_open_cases,
                count=open_cases_count,
                badge_variant="warning",
                extra_classes="ml-auto",
            ),
        ]

        if status_counts is None:
            with tab_nav(
                tabs,
                hx_get=lazy_counts_url,
                hx_trigger="load",
                hx_target="this",
                hx_swap="outerHTML",
            ):
                pass
        else:
            with tab_nav(tabs):
                pass

    @contextlib.contextmanager
    def render(
        self,
        request: Request,
        organizations: list[Organization],
        status_filter: OrganizationStatus | None,
        status_counts: dict[OrganizationStatus, int] | None,
        page: int,
        has_more: bool,
        current_sort: str = "priority",
        current_direction: str = "asc",
        countries: list[str] | None = None,
        selected_country: str | None = None,
        selected_first_reviews: str | None = None,
        selected_q: str | None = None,
        selected_risk_level: str | None = None,
        selected_days_in_status: str | None = None,
        selected_has_appeal: str | None = None,
        selected_flagged_names: str | None = None,
        selected_deleted: DeletedFilter = "exclude",
        signals_by_org: dict[uuid.UUID, Signals] | None = None,
        open_case_org_ids: set[uuid.UUID] | None = None,
        awaiting_reply_org_ids: set[uuid.UUID] | None = None,
        selected_open_cases: bool = False,
        open_cases_count: int = 0,
        search_too_short: bool = False,
        lazy_counts_url: str | None = None,
    ) -> Generator[None]:
        """Render the complete list view."""

        with tag.div(classes="flex items-center justify-between mb-6"):
            with tag.div(classes="flex flex-col gap-1"):
                with tag.h1(classes="text-2xl font-medium tracking-tight"):
                    text("Organizations")
                with tag.p(classes="text-sm text-base-content/50"):
                    text("Review, manage, and monitor seller accounts.")

        self.render_status_tabs(
            request,
            status_filter,
            status_counts,
            selected_open_cases,
            open_cases_count,
            lazy_counts_url=lazy_counts_url,
        )

        # Search and filters section
        with tag.div(classes="my-6"):
            # Preserve `status` via hx-vals, not a hidden input: with
            # `change from:.filter-select` HTMX may serialize from the
            # select and drop sibling form inputs, leaking Snoozed orgs
            # into the Review tab.
            form_attrs: dict[str, Any] = {
                "id": "filter-form",
                "classes": "space-y-4",
                "hx_get": str(request.url_for("organizations:list")),
                "hx_trigger": "submit, change from:.filter-select",
                "hx_target": "#org-list",
                "hx_push_url": "true",
            }
            if status_filter is not None:
                form_attrs["hx_vals"] = json.dumps({"status": status_filter.value})
            elif selected_open_cases:
                form_attrs["hx_vals"] = json.dumps({"status": "open_cases"})

            with tag.form(**form_attrs):
                # Search bar with filter toggle
                with tag.div(classes="flex items-center gap-2.5"):
                    with tag.label(
                        classes="input input-bordered flex h-10 flex-1 items-center gap-2.5 rounded-xl border-base-200 bg-base-100 px-3.5 text-sm"
                    ):
                        with tag.span(
                            classes="icon-search text-[15px] text-base-content/40"
                        ):
                            pass
                        search_attrs: dict[str, str] = {
                            "type": "search",
                            "placeholder": "Search by organization name or slug...",
                            "classes": "grow bg-transparent text-sm outline-none filter-input placeholder:text-base-content/40",
                            "name": "q",
                            "hx-trigger": "keyup changed delay:300ms",
                        }
                        if selected_q:
                            search_attrs["value"] = selected_q
                        with tag.input(**search_attrs):
                            pass

                    # Advanced filters toggle button
                    with tag.button(
                        type="button",
                        id="filter-toggle-btn",
                        classes="btn btn-sm h-10 gap-2 rounded-xl border border-base-200 bg-base-100 px-4 font-normal text-base-content/80 hover:bg-base-200/60",
                        _="on click toggle .hidden on #advanced-filters",
                    ):
                        with tag.span(
                            classes="icon-sliders-horizontal text-[14px] text-base-content/60"
                        ):
                            pass
                        text("Filters")

                    has_active_filters = any(
                        [
                            selected_q,
                            selected_country,
                            selected_risk_level,
                            selected_days_in_status,
                            selected_has_appeal,
                            selected_flagged_names,
                            selected_first_reviews,
                            selected_deleted != "exclude",
                        ]
                    )
                    if has_active_filters:
                        with tag.button(
                            type="button",
                            id="clear-filters-btn",
                            classes="btn btn-sm btn-ghost h-10 rounded-xl text-xs text-base-content/60",
                            _="on click set value of <input.filter-input/> to '' then set value of <select.filter-select/> to '' then trigger submit on #filter-form",
                        ):
                            text("Clear")

                # Advanced filters (hidden by default)
                with tag.div(
                    id="advanced-filters",
                    classes="hidden mt-3 rounded-2xl border border-base-200/70 bg-base-100 p-5",
                ):
                    with tag.div(classes="space-y-3"):
                        # Row 1: Basic filters
                        with tag.div(classes="grid grid-cols-1 md:grid-cols-3 gap-3"):
                            # Country filter
                            with tag.div():
                                with tag.label(classes="label"):
                                    with tag.span(
                                        classes="label-text text-xs font-semibold"
                                    ):
                                        text("Country")
                                with tag.select(
                                    classes="select select-bordered select-sm w-full filter-select",
                                    name="country",
                                ):
                                    with tag.option(value=""):
                                        text("All Countries")
                                    if countries:
                                        for country_code in countries:
                                            country = pycountry.countries.get(
                                                alpha_2=country_code
                                            )
                                            display_name = (
                                                country.name
                                                if country
                                                else country_code
                                            )
                                            option_attrs = {"value": country_code}
                                            if selected_country == country_code:
                                                option_attrs["selected"] = ""
                                            with tag.option(**option_attrs):
                                                text(f"{country_code} - {display_name}")

                            # Risk filter
                            with tag.div():
                                with tag.label(classes="label"):
                                    with tag.span(
                                        classes="label-text text-xs font-semibold"
                                    ):
                                        text("Risk Level")
                                with tag.select(
                                    classes="select select-bordered select-sm w-full filter-select",
                                    name="risk_level",
                                ):
                                    for opt_value, opt_label in (
                                        ("", "All Risk Levels"),
                                        ("high", "High (≥75)"),
                                        ("medium", "Medium (50-74)"),
                                        ("low", "Low (<50)"),
                                        ("unscored", "Unscored"),
                                    ):
                                        opt_attrs: dict[str, str] = {"value": opt_value}
                                        if (selected_risk_level or "") == opt_value:
                                            opt_attrs["selected"] = ""
                                        with tag.option(**opt_attrs):
                                            text(opt_label)

                            # Days in status
                            with tag.div():
                                with tag.label(classes="label"):
                                    with tag.span(
                                        classes="label-text text-xs font-semibold"
                                    ):
                                        text("Days in Status")
                                with tag.select(
                                    classes="select select-bordered select-sm w-full filter-select",
                                    name="days_in_status",
                                ):
                                    for opt_value, opt_label in (
                                        ("", "Any Duration"),
                                        ("1", ">1 day"),
                                        ("3", ">3 days"),
                                        ("7", ">7 days"),
                                        ("30", ">30 days"),
                                    ):
                                        opt_attrs = {"value": opt_value}
                                        if (selected_days_in_status or "") == opt_value:
                                            opt_attrs["selected"] = ""
                                        with tag.option(**opt_attrs):
                                            text(opt_label)

                        # Row 2: Appeal filter
                        with tag.div(classes="grid grid-cols-1 md:grid-cols-3 gap-3"):
                            # Has appeal
                            with tag.div():
                                with tag.label(classes="label"):
                                    with tag.span(
                                        classes="label-text text-xs font-semibold"
                                    ):
                                        text("Appeal Status")
                                with tag.select(
                                    classes="select select-bordered select-sm w-full filter-select",
                                    name="has_appeal",
                                ):
                                    for opt_value, opt_label in (
                                        ("", "All"),
                                        ("pending", "Pending Appeal"),
                                        ("reviewed", "Reviewed"),
                                        ("none", "No Appeal"),
                                    ):
                                        opt_attrs = {"value": opt_value}
                                        if (selected_has_appeal or "") == opt_value:
                                            opt_attrs["selected"] = ""
                                        with tag.option(**opt_attrs):
                                            text(opt_label)

                            # Deleted
                            with tag.div():
                                with tag.label(classes="label"):
                                    with tag.span(
                                        classes="label-text text-xs font-semibold"
                                    ):
                                        text("Deleted")
                                with tag.select(
                                    classes="select select-bordered select-sm w-full filter-select",
                                    name="deleted",
                                ):
                                    for opt_value, opt_label in (
                                        ("exclude", "Exclude Deleted"),
                                        ("include", "Include Deleted"),
                                        ("only", "Only Deleted"),
                                    ):
                                        opt_attrs = {"value": opt_value}
                                        if selected_deleted == opt_value:
                                            opt_attrs["selected"] = ""
                                        with tag.option(**opt_attrs):
                                            text(opt_label)

                            with tag.div():
                                with tag.label(classes="label"):
                                    with tag.span(
                                        classes="label-text text-xs font-semibold"
                                    ):
                                        text("Flagged Names")
                                with tag.select(
                                    classes="select select-bordered select-sm w-full filter-select",
                                    name="flagged_names",
                                ):
                                    for opt_value, opt_label in (
                                        ("", "All"),
                                        ("true", "Has flagged names"),
                                    ):
                                        opt_attrs = {"value": opt_value}
                                        if (selected_flagged_names or "") == opt_value:
                                            opt_attrs["selected"] = ""
                                        with tag.option(**opt_attrs):
                                            text(opt_label)

                            # Only meaningful on the Review tab
                            if status_filter == OrganizationStatus.REVIEW:
                                with tag.div():
                                    with tag.label(classes="label"):
                                        with tag.span(
                                            classes="label-text text-xs font-semibold"
                                        ):
                                            text("First Reviews")
                                    with tag.select(
                                        classes="select select-bordered select-sm w-full filter-select",
                                        name="first_reviews",
                                    ):
                                        for opt_value, opt_label in (
                                            ("", "All reviews"),
                                            ("true", "Only first reviews"),
                                            ("false", "Exclude first reviews"),
                                        ):
                                            opt_attrs = {"value": opt_value}
                                            if (
                                                selected_first_reviews or ""
                                            ) == opt_value:
                                                opt_attrs["selected"] = ""
                                            with tag.option(**opt_attrs):
                                                text(opt_label)

        self._render_org_list(
            request,
            organizations,
            status_filter,
            page,
            has_more,
            current_sort,
            current_direction,
            signals_by_org,
            open_case_org_ids,
            awaiting_reply_org_ids,
            selected_open_cases,
            search_too_short,
        )

        yield

    def _render_org_list(
        self,
        request: Request,
        organizations: list[Organization],
        status_filter: OrganizationStatus | None,
        page: int,
        has_more: bool,
        current_sort: str,
        current_direction: str,
        signals_by_org: dict[uuid.UUID, Signals] | None = None,
        open_case_org_ids: set[uuid.UUID] | None = None,
        awaiting_reply_org_ids: set[uuid.UUID] | None = None,
        selected_open_cases: bool = False,
        search_too_short: bool = False,
    ) -> None:
        """Render the ``#org-list`` block — table with Review-only columns.

        Shared by ``render`` (full page) and ``render_table_only`` (HTMX
        partial swap), so both paths agree on column count.
        """
        signals_by_org = signals_by_org or {}
        open_case_org_ids = open_case_org_ids or set()
        awaiting_reply_org_ids = awaiting_reply_org_ids or set()
        is_review_tab = status_filter == OrganizationStatus.REVIEW
        # "Open cases" isn't an OrganizationStatus, so carry it as the status
        # query value to preserve the selection across HTMX sort/pagination.
        status_param = (
            status_filter.value
            if status_filter is not None
            else ("open_cases" if selected_open_cases else None)
        )

        with tag.div(
            id="org-list",
            classes="overflow-hidden rounded-2xl border border-base-200/70 bg-base-100",
        ):
            if not organizations:
                with tag.div(classes="py-10"):
                    if search_too_short:
                        with empty_state(
                            "Keep Typing",
                            f"Enter at least {MIN_SEARCH_LENGTH} characters to search.",
                        ):
                            pass
                    else:
                        with empty_state(
                            "No Organizations Found",
                            "No organizations match your current filters.",
                        ):
                            pass
            else:
                with tag.div(classes="overflow-x-auto"):
                    with tag.table(classes="table w-full"):
                        with tag.thead():
                            with tag.tr(classes="border-b border-base-200/70"):
                                with self.sortable_header(
                                    request,
                                    "Organization",
                                    "name",
                                    current_sort,
                                    current_direction,
                                    status_param=status_param,
                                ):
                                    pass

                                if is_review_tab:
                                    with self.sortable_header(
                                        request,
                                        "Priority",
                                        "priority",
                                        current_sort,
                                        current_direction,
                                        "center",
                                        status_param=status_param,
                                    ):
                                        pass

                                with self.sortable_header(
                                    request,
                                    "Country",
                                    "country",
                                    current_sort,
                                    current_direction,
                                    status_param=status_param,
                                ):
                                    pass

                                with self.sortable_header(
                                    request,
                                    "Created",
                                    "created",
                                    current_sort,
                                    current_direction,
                                    status_param=status_param,
                                ):
                                    pass

                                with self.sortable_header(
                                    request,
                                    "In Status",
                                    "status_duration",
                                    current_sort,
                                    current_direction,
                                    "center",
                                    status_param=status_param,
                                ):
                                    pass

                                if not is_review_tab:
                                    with self.sortable_header(
                                        request,
                                        "Risk",
                                        "risk",
                                        current_sort,
                                        current_direction,
                                        "center",
                                        status_param=status_param,
                                    ):
                                        pass

                                with self.sortable_header(
                                    request,
                                    "Balance",
                                    "total_balance",
                                    current_sort,
                                    current_direction,
                                    "right",
                                    status_param=status_param,
                                ):
                                    pass

                                with tag.th(
                                    classes="pr-5 text-right text-[11px] font-medium uppercase tracking-wider text-base-content/45"
                                ):
                                    text("")

                        with tag.tbody():
                            for org in organizations:
                                with self.organization_row(
                                    request,
                                    org,
                                    signals=signals_by_org.get(org.id),
                                    has_open_case=org.id in open_case_org_ids,
                                    awaiting_reply=org.id in awaiting_reply_org_ids,
                                    link_to_case=selected_open_cases,
                                ):
                                    pass

                self.pagination_controls(
                    request,
                    page,
                    has_more,
                    current_sort,
                    current_direction,
                    status_param,
                )

    @contextlib.contextmanager
    def render_table_only(
        self,
        request: Request,
        organizations: list[Organization],
        status_filter: OrganizationStatus | None,
        page: int,
        has_more: bool,
        current_sort: str = "priority",
        current_direction: str = "asc",
        *,
        signals_by_org: dict[uuid.UUID, Signals] | None = None,
        open_case_org_ids: set[uuid.UUID] | None = None,
        awaiting_reply_org_ids: set[uuid.UUID] | None = None,
        selected_open_cases: bool = False,
        search_too_short: bool = False,
    ) -> Generator[None]:
        """Render only the organization table (for HTMX updates)."""

        self._render_org_list(
            request,
            organizations,
            status_filter,
            page,
            has_more,
            current_sort,
            current_direction,
            signals_by_org,
            open_case_org_ids,
            awaiting_reply_org_ids,
            selected_open_cases,
            search_too_short,
        )

        yield


__all__ = ["MIN_SEARCH_LENGTH", "OrganizationListView"]
