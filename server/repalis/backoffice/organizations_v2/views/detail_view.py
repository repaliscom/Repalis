"""Organization detail view with horizontal tabs and sidebar."""

import contextlib
import urllib.parse
from collections.abc import Generator
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request
from tagflow import classes, tag, text

from repalis.config import settings
from repalis.models import Organization, User
from repalis.models.organization import OrganizationStatus, SnoozeType
from repalis.organization_review.schemas import ReviewVerdict
from repalis.startup_program.service import StartupProgramStatus

from ...components import (
    Tab,
    button,
    card,
    status_badge,
    tab_nav,
)
from ...components._clipboard_button import clipboard_button


def _get_logfire_url(organization_id: UUID) -> str:
    params = {
        "q": f"attributes->>'subject_id' = '{organization_id}'",
        "last": "30d",
    }
    return f"https://logfire-us.pydantic.dev/repalis/repalis?{urllib.parse.urlencode(params)}"


class OrganizationDetailView:
    """Render the organization detail view with horizontal section tabs."""

    def __init__(
        self,
        organization: Organization,
        ai_verdict: str = "",
        owner_email: str | None = None,
        impersonate_user: User | None = None,
        startup_program_status: str | None = None,
        has_open_case: bool = False,
        has_risk_signals: bool = False,
        has_flagged_names: bool = False,
    ):
        self.org = organization
        self.ai_verdict = ai_verdict
        self.owner_email = owner_email
        self.impersonate_user = impersonate_user
        self.has_open_case = has_open_case
        self.has_risk_signals = has_risk_signals
        self.has_flagged_names = has_flagged_names
        # Startup Program status string is derived via the Repalis API and
        # populated by the endpoint; ``None`` means "feature disabled" OR
        # "not invited". The card collapses both into the same rendering.
        self.startup_program_status = startup_program_status

    @contextlib.contextmanager
    def section_tabs(
        self, request: Request, current_section: str = "overview"
    ) -> Generator[None]:
        """Render horizontal section navigation tabs."""
        tabs = [
            Tab(
                "Overview",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=overview",
                active=current_section == "overview",
            ),
            Tab(
                "Team",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=team",
                active=current_section == "team",
            ),
            Tab(
                "Account",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=account",
                active=current_section == "account",
            ),
            Tab(
                "Files",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=files",
                active=current_section == "files",
            ),
            Tab(
                "Reviews",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=reviews",
                active=current_section == "reviews",
                dot=self.has_risk_signals or self.has_flagged_names,
                badge_variant="error" if self.has_risk_signals else "warning",
            ),
            Tab(
                "Support Cases",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=support_case",
                active=current_section == "support_case",
                dot=self.has_open_case,
                badge_variant="warning",
            ),
            Tab(
                "Settings",
                str(
                    request.url_for("organizations:detail", organization_id=self.org.id)
                )
                + "?section=settings",
                active=current_section == "settings",
            ),
        ]

        with tab_nav(tabs):
            pass
        yield

    def _render_action_btn(
        self,
        label: str,
        *,
        tone: str = "neutral",
        **attrs: Any,
    ) -> None:
        tone_cls = {
            "primary": "btn btn-sm btn-primary w-full font-medium",
            "neutral": "btn btn-sm btn-ghost w-full border border-base-300/70 bg-base-200/25 font-normal text-base-content/85 hover:border-base-300 hover:bg-base-200/70",
            "danger": "btn btn-sm btn-ghost w-full border border-error/25 bg-base-100 font-normal text-error/90 hover:border-error/45 hover:bg-error/10",
            "warning": "btn btn-sm btn-ghost w-full border border-warning/30 bg-base-100 font-normal text-warning hover:border-warning/50 hover:bg-warning/10",
        }.get(tone, "btn btn-sm btn-ghost w-full border border-base-200/80")
        with tag.button(type="button", classes=tone_cls, **attrs):
            text(label)

    def _render_create_review_ticket_button(self, request: Request) -> None:
        self._render_action_btn(
            "Create Plain Ticket",
            tone="neutral",
            hx_get=str(
                request.url_for(
                    "organizations:create_review_ticket",
                    organization_id=self.org.id,
                )
            ),
            hx_target="#modal",
        )

    def _render_startup_program_card(self, request: Request) -> None:
        """Show Startup Program state and an Invite action.

        Status comes from the Repalis API (customer + discount), pre-computed
        by the endpoint and passed in as ``startup_program_status``. The
        "no Repalis customer" case shows up as ``None`` (same as "not invited")
        — clicking Invite surfaces the specific error via toast.
        """
        if not settings.STARTUP_PROGRAM_ENABLED:
            return
        with card(bordered=True, classes="mb-4"):
            with tag.h3(classes="font-bold text-sm uppercase tracking-wide mb-3"):
                text("Startup Program")

            status_value = self.startup_program_status
            with tag.div(classes="flex items-center gap-2 mb-3 text-sm"):
                with tag.span(classes="text-base-content/60"):
                    text("Status")
                with tag.div(classes="badge"):
                    if status_value == StartupProgramStatus.invited:
                        classes("badge-success")
                        text("Invited")
                    elif status_value == StartupProgramStatus.consumed:
                        classes("badge-neutral")
                        text("Consumed")
                    else:
                        classes("badge-ghost")
                        text("Not invited")

            if status_value not in (
                StartupProgramStatus.invited,
                StartupProgramStatus.consumed,
            ):
                with tag.div(classes="w-full"):
                    with button(
                        variant="primary",
                        size="sm",
                        hx_post=str(
                            request.url_for(
                                "organizations:startup_program_mark_invited",
                                organization_id=self.org.id,
                            )
                        ),
                        hx_swap="none",
                        hx_confirm=(
                            "Invite this organization to the Startup "
                            "Program? A 100% discount on Scale (12 months, "
                            "single use) will be created."
                        ),
                    ):
                        text("Invite")
            elif status_value == StartupProgramStatus.invited:
                # Discount is still unused — safe to revoke. Once consumed
                # the discount is part of billing history and can't be removed.
                with tag.div(classes="w-full"):
                    with button(
                        variant="secondary",
                        size="sm",
                        outline=True,
                        hx_post=str(
                            request.url_for(
                                "organizations:startup_program_uninvite",
                                organization_id=self.org.id,
                            )
                        ),
                        hx_swap="none",
                        hx_confirm=(
                            "Remove this organization's unused Startup "
                            "Program discount? They will no longer be able "
                            "to claim it."
                        ),
                    ):
                        text("Uninvite")

    @contextlib.contextmanager
    def right_sidebar(self, request: Request) -> Generator[None]:
        """Render clean, cohesive right rail: Actions first, then Details & Notes."""
        with tag.aside(
            classes="w-full lg:w-72 xl:w-80 shrink-0 flex flex-col gap-5 lg:sticky lg:top-0 lg:self-start"
        ):
            # 1. Actions Card
            with card(bordered=True):
                with tag.h3(classes="text-sm font-medium mb-3.5"):
                    text("Actions")

                with tag.div(classes="flex flex-col gap-2"):
                    is_blocked = self.org.is_blocked()

                    if is_blocked:
                        self._render_action_btn(
                            "Unblock & Approve",
                            tone="primary",
                            hx_get=str(
                                request.url_for(
                                    "organizations:unblock_approve_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    elif self.org.status == OrganizationStatus.DENIED:
                        self._render_action_btn(
                            "Approve",
                            tone="primary",
                            hx_get=str(
                                request.url_for(
                                    "organizations:approve_denied_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Set Offboarding",
                            tone="neutral",
                            hx_get=str(
                                request.url_for(
                                    "organizations:offboard_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        if (
                            self.org.review
                            and self.org.review.appeal_submitted_at
                            and self.org.review.appeal_decision is None
                        ):
                            self._render_action_btn(
                                "Deny Appeal",
                                tone="danger",
                                hx_get=str(
                                    request.url_for(
                                        "organizations:deny_appeal_dialog",
                                        organization_id=self.org.id,
                                    )
                                ),
                                hx_target="#modal",
                            )

                    elif self.org.status == OrganizationStatus.ACTIVE:
                        self._render_action_btn(
                            "Set Under Review",
                            tone="neutral",
                            hx_get=str(
                                request.url_for(
                                    "organizations:under_review_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Deny",
                            tone="danger",
                            hx_get=str(
                                request.url_for(
                                    "organizations:deny_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    elif self.org.status == OrganizationStatus.REVIEW:
                        current_threshold = self.org.next_review_threshold or 0
                        suggested_threshold = max(25000, current_threshold * 2)
                        threshold_dollars = suggested_threshold // 100
                        is_override = self.ai_verdict == ReviewVerdict.DENY.value

                        if is_override:
                            self._render_action_btn(
                                "Approve",
                                tone="primary",
                                hx_get=str(
                                    request.url_for(
                                        "organizations:approve_dialog",
                                        organization_id=self.org.id,
                                    )
                                ),
                                hx_target="#modal",
                            )
                        else:
                            with tag.form(
                                hx_post=str(
                                    request.url_for(
                                        "organizations:approve_dialog",
                                        organization_id=self.org.id,
                                    )
                                ),
                                classes="flex w-full gap-2",
                            ):
                                with tag.label(
                                    classes="input input-bordered input-sm flex flex-1 items-center gap-1 rounded-lg bg-base-100"
                                ):
                                    with tag.span(classes="text-base-content/40"):
                                        text("$")
                                    with tag.input(
                                        type="number",
                                        name="threshold",
                                        value=str(threshold_dollars),
                                        classes="w-full bg-transparent font-mono text-xs outline-none [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none",
                                    ):
                                        pass
                                with tag.button(
                                    type="submit",
                                    classes="btn btn-sm btn-primary font-medium",
                                ):
                                    text("Approve")

                        self._render_action_btn(
                            "Snooze",
                            tone="neutral",
                            hx_get=str(
                                request.url_for(
                                    "organizations:snooze_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Set Offboarding",
                            tone="neutral",
                            hx_get=str(
                                request.url_for(
                                    "organizations:offboard_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Deny",
                            tone="danger",
                            hx_get=str(
                                request.url_for(
                                    "organizations:deny_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    elif self.org.status == OrganizationStatus.SNOOZED:
                        deadline = self.org.snoozed_until
                        snooze_type = self.org.snooze_type or SnoozeType.NEXT_SALE
                        if deadline is not None:
                            now = datetime.now(UTC)
                            with tag.div(
                                classes="mb-1 rounded-xl border border-warning/25 bg-warning/10 p-3 text-xs"
                            ):
                                with tag.p(classes="font-medium text-warning"):
                                    text(f"Snoozed {self.org.snooze_count} time(s)")
                                with tag.p(classes="text-base-content/70 mt-0.5"):
                                    text(snooze_type.get_display_name())
                                if now < deadline:
                                    remaining = deadline - now
                                    hours, seconds = divmod(remaining.seconds, 3600)
                                    minutes = seconds // 60
                                    countdown = (
                                        f"{remaining.days}d {hours}h"
                                        if remaining.days > 0
                                        else f"{hours}h {minutes}m"
                                    )
                                    with tag.p(classes="text-base-content/60 mt-0.5"):
                                        text(f"Remaining: {countdown}")
                                elif snooze_type == SnoozeType.NEXT_SALE:
                                    with tag.p(classes="text-base-content/60 mt-0.5"):
                                        text("Next sale triggers re-review")
                                else:
                                    with tag.p(classes="text-base-content/60 mt-0.5"):
                                        text("Auto re-review pending")

                        self._render_action_btn(
                            "Approve",
                            tone="primary",
                            hx_get=str(
                                request.url_for(
                                    "organizations:approve_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Unsnooze → Review",
                            tone="neutral",
                            hx_post=str(
                                request.url_for(
                                    "organizations:unsnooze",
                                    organization_id=self.org.id,
                                )
                            ),
                        )
                        self._render_action_btn(
                            "Deny",
                            tone="danger",
                            hx_get=str(
                                request.url_for(
                                    "organizations:deny_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    elif self.org.status == OrganizationStatus.OFFBOARDING:
                        self._render_action_btn(
                            "Complete Offboarding",
                            tone="primary",
                            hx_get=str(
                                request.url_for(
                                    "organizations:offboarded_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Set Under Review",
                            tone="neutral",
                            hx_get=str(
                                request.url_for(
                                    "organizations:under_review_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Deny",
                            tone="danger",
                            hx_get=str(
                                request.url_for(
                                    "organizations:deny_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    elif self.org.status == OrganizationStatus.CREATED:
                        self._render_action_btn(
                            "Activate",
                            tone="primary",
                            hx_get=str(
                                request.url_for(
                                    "organizations:activate_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )
                        self._render_action_btn(
                            "Deny",
                            tone="danger",
                            hx_get=str(
                                request.url_for(
                                    "organizations:deny_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    elif self.org.status == OrganizationStatus.OFFBOARDED:
                        with tag.div(
                            classes="rounded-xl border border-base-200 bg-base-200/30 p-3 text-xs text-base-content/60"
                        ):
                            text(
                                "Terminal state. New payments blocked; remaining balance released for payout."
                            )

                    if self.org.status in {
                        OrganizationStatus.ACTIVE,
                        OrganizationStatus.REVIEW,
                        OrganizationStatus.SNOOZED,
                    }:
                        self._render_action_btn(
                            "Reset Onboarding",
                            tone="warning",
                            hx_get=str(
                                request.url_for(
                                    "organizations:reset_onboarding_dialog",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_target="#modal",
                        )

                    with tag.div(classes="my-1.5 border-t border-base-200/70"):
                        pass

                    self._render_create_review_ticket_button(request)
                    self._render_action_btn(
                        "Block Organization",
                        tone="danger",
                        hx_get=str(
                            request.url_for(
                                "organizations:block_dialog",
                                organization_id=self.org.id,
                            )
                        ),
                        hx_target="#modal",
                    )

            # 2. Details Card (Clean hairline key-value rows)
            with card(bordered=True):
                with tag.h3(classes="text-sm font-medium mb-2"):
                    text("Details")

                with tag.dl(classes="divide-y divide-base-200/60 text-xs"):
                    with tag.div(
                        classes="flex items-center justify-between gap-2 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50 shrink-0"):
                            text("Slug")
                        with tag.dd(classes="flex items-center gap-1.5 min-w-0"):
                            with tag.span(
                                classes="truncate font-mono text-base-content/85"
                            ):
                                text(self.org.slug)
                            with clipboard_button(self.org.slug):
                                pass

                    if self.org.slug_history:
                        with tag.div(classes="py-2.5"):
                            with tag.dt(classes="text-base-content/50 mb-1.5"):
                                text("Previous Slugs")
                            with tag.dd(classes="space-y-1"):
                                for entry in self.org.slug_history:
                                    with tag.div(
                                        classes="flex items-center justify-between gap-2"
                                    ):
                                        with tag.span(
                                            classes="font-mono text-base-content/75"
                                        ):
                                            text(entry.get("slug", ""))
                                        deleted_at_raw = entry.get("deleted_at")
                                        if deleted_at_raw:
                                            deleted_at_dt = datetime.fromisoformat(
                                                deleted_at_raw
                                            )
                                            days_ago = (
                                                datetime.now(UTC) - deleted_at_dt
                                            ).days
                                            with tag.span(
                                                classes="text-[11px] text-base-content/45"
                                            ):
                                                text(f"{days_ago}d ago")

                    with tag.div(
                        classes="flex items-center justify-between gap-2 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50 shrink-0"):
                            text("Org ID")
                        with tag.dd(classes="flex items-center gap-1.5 min-w-0"):
                            with tag.span(
                                classes="truncate font-mono text-base-content/75",
                                title=str(self.org.id),
                            ):
                                text(str(self.org.id))
                            with clipboard_button(str(self.org.id)):
                                pass

                    with tag.div(
                        classes="flex items-center justify-between gap-2 py-2.5"
                    ):
                        with tag.dt(classes="text-base-content/50 shrink-0"):
                            text("Email")
                        with tag.dd(classes="flex items-center gap-1.5 min-w-0"):
                            with tag.span(
                                classes="truncate font-mono text-base-content/85",
                                title=self.org.email or "",
                            ):
                                text(self.org.email or "—")
                            if self.org.email:
                                with clipboard_button(self.org.email):
                                    pass

                    if self.org.payout_account:
                        with tag.div(
                            classes="flex items-center justify-between gap-2 py-2.5"
                        ):
                            with tag.dt(classes="text-base-content/50"):
                                text("Country")
                            with tag.dd(classes="font-mono text-base-content/85"):
                                text(self.org.payout_account.country)

                    if self.org.status_updated_at:
                        days = (datetime.now(UTC) - self.org.status_updated_at).days
                        with tag.div(
                            classes="flex items-center justify-between gap-2 py-2.5"
                        ):
                            with tag.dt(classes="text-base-content/50"):
                                text("In Status")
                            with tag.dd(
                                classes="font-mono text-base-content/85 tabular-nums"
                            ):
                                text(f"{days}d")

            # 3. Internal Note Card
            with card(bordered=True):
                with tag.div(classes="mb-2.5 flex items-center justify-between"):
                    with tag.h3(classes="text-sm font-medium"):
                        text("Internal Note")
                    note_route = (
                        "organizations:edit_note"
                        if self.org.internal_notes
                        else "organizations:add_note"
                    )
                    with tag.button(
                        type="button",
                        classes="text-xs text-base-content/55 hover:text-base-content transition-colors cursor-pointer",
                        hx_get=str(
                            request.url_for(note_route, organization_id=self.org.id)
                        ),
                        hx_target="#modal",
                    ):
                        text("Edit" if self.org.internal_notes else "Add")

                if self.org.internal_notes:
                    with tag.div(
                        classes="whitespace-pre-wrap text-xs leading-relaxed text-base-content/75"
                    ):
                        text(self.org.internal_notes)
                else:
                    with tag.p(classes="text-xs text-base-content/40"):
                        text("No internal notes yet.")

            self._render_startup_program_card(request)

            yield

    @contextlib.contextmanager
    def main_content(
        self, request: Request, section: str = "overview"
    ) -> Generator[None]:
        """Render main content area (delegated to section components)."""
        with tag.main(classes="flex-1 min-w-0"):
            # Section content will be rendered by specific section components
            yield

    @contextlib.contextmanager
    def render(self, request: Request, section: str = "overview") -> Generator[None]:
        """Render the complete detail view with top tabs."""

        # Hero Header
        monogram = (self.org.name or self.org.slug or "?").strip()[:1].upper()
        days_created = (datetime.now(UTC) - self.org.created_at).days

        with tag.div(classes="mb-6"):
            with tag.div(classes="flex flex-wrap items-center justify-between gap-4"):
                with tag.div(classes="flex items-center gap-3.5 min-w-0 flex-1"):
                    with tag.div(
                        classes="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-base-200 bg-base-200/40 text-base font-medium text-base-content/80"
                    ):
                        text(monogram)
                    with tag.div(classes="flex flex-col gap-0.5 min-w-0"):
                        with tag.div(classes="flex items-center gap-2.5 min-w-0"):
                            with tag.h1(
                                classes="truncate text-2xl font-medium tracking-tight",
                                title=self.org.name,
                            ):
                                text(self.org.name)
                            with tag.div(classes="shrink-0"):
                                with status_badge(self.org.status):
                                    pass
                        with tag.div(
                            classes="flex items-center gap-2 text-xs text-base-content/50"
                        ):
                            with tag.span(classes="font-mono"):
                                text(self.org.slug)
                            with tag.span():
                                text("·")
                            with tag.span():
                                text(f"Created {days_created}d ago")

                with tag.div(classes="flex items-center gap-2"):
                    if self.impersonate_user:
                        with tag.form(
                            hx_post=str(
                                request.url_for("backoffice:start_impersonation")
                            ),
                            hx_confirm=f"Impersonate {self.impersonate_user.email}?",
                        ):
                            with tag.input(
                                type="hidden",
                                name="user_id",
                                value=str(self.impersonate_user.id),
                            ):
                                pass
                            with tag.input(
                                type="hidden",
                                name="organization_id",
                                value=str(self.org.id),
                            ):
                                pass
                            with tag.button(
                                type="submit",
                                classes="btn btn-sm h-9 gap-2 rounded-xl border border-base-200 bg-base-100 px-3.5 font-normal text-base-content/80 hover:bg-base-200/60",
                                title=f"Sign in as {self.impersonate_user.email}",
                            ):
                                with tag.span(
                                    classes="icon-user-check text-[14px] opacity-70"
                                ):
                                    pass
                                text("Impersonate")

                    # Top-right menu
                    with tag.div(classes="dropdown dropdown-end"):
                        with tag.button(
                            classes="btn btn-sm btn-ghost h-9 w-9 rounded-xl border border-base-200 bg-base-100 p-0 hover:bg-base-200/60",
                            tabindex="0",
                            **{"aria-label": "More options"},
                        ):
                            with tag.span(classes="icon-ellipsis text-[15px]"):
                                pass
                        with tag.ul(
                            classes="dropdown-content menu z-20 mt-2 w-56 rounded-xl border border-base-200 bg-base-100 p-1.5 shadow-lg",
                            tabindex="0",
                        ):
                            with tag.li():
                                with tag.a(
                                    hx_post=str(
                                        request.url_for(
                                            "organizations:run_review_agent",
                                            organization_id=self.org.id,
                                        )
                                    ),
                                    hx_confirm="Run organization review agent?",
                                ):
                                    text("Run Review Agent")
                            with tag.li():
                                with tag.a(
                                    href=f"https://app.plain.com/workspace/w_01JE9TRRX9KT61D8P2CH77XDQM/search/?q={self.owner_email or self.org.slug}",
                                    target="_blank",
                                ):
                                    text("Search in Plain")
                            with tag.li():
                                with tag.a(
                                    href=_get_logfire_url(self.org.id),
                                    target="_blank",
                                ):
                                    text("View API Logs in Logfire")
                            with tag.li():
                                with tag.a(
                                    hx_get=str(
                                        request.url_for(
                                            "organizations:import_orders",
                                            organization_id=self.org.id,
                                        )
                                    ),
                                    hx_target="#modal",
                                ):
                                    text("Import Orders")
                            with tag.li():
                                with tag.a(
                                    hx_get=str(
                                        request.url_for(
                                            "organizations:add_payment_method_domain",
                                            organization_id=self.org.id,
                                        )
                                    ),
                                    hx_target="#modal",
                                ):
                                    text("Add Domain to Allowlist")
                            if (
                                self.org.payout_account
                                and self.org.payout_account.type == "stripe"
                            ):
                                with tag.li():
                                    with tag.a(
                                        hx_post=str(
                                            request.url_for(
                                                "organizations:resync_stripe_account",
                                                organization_id=self.org.id,
                                            )
                                        ),
                                        hx_confirm="Resync account data from Stripe?",
                                    ):
                                        text("Resync Stripe Account")
                            with tag.li(classes="border-t border-base-200 mt-1 pt-1"):
                                with tag.a(
                                    hx_get=str(
                                        request.url_for(
                                            "organizations:delete_dialog",
                                            organization_id=self.org.id,
                                        )
                                    ),
                                    hx_target="#modal",
                                ):
                                    text("Delete Organization")

        # Section tabs (scrollable on mobile)
        with tag.div(classes="mb-6 overflow-x-auto"):
            with self.section_tabs(request, section):
                pass

        # Two-column layout: main content + right sidebar (stacks on mobile)
        with tag.div(classes="flex flex-col lg:flex-row gap-6"):
            # Main content (will be filled by section components)
            with self.main_content(request, section):
                yield

            # Right sidebar
            with self.right_sidebar(request):
                pass


__all__ = ["OrganizationDetailView"]
