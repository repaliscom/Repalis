"""Overview section with review, payment, setup/checklist and profile cards."""

import contextlib
import json
from collections.abc import Generator, Sequence
from datetime import datetime
from urllib.parse import urlparse

from fastapi import Request
from tagflow import tag, text

from repalis.enums import PayoutAccountStatus
from repalis.models import (
    Organization,
    OrganizationDomain,
    OrganizationEmail,
    OrganizationReviewFeedback,
)
from repalis.models.organization_risk_signal import OrganizationRiskSignal
from repalis.organization_review.collectors.setup import is_on_verified_domain
from repalis.organization_review.report import AnyAgentReport
from repalis.organization_review.schemas import DimensionAssessment, ReviewVerdict
from repalis.organization_review.thresholds import (
    AUTH_RATE,
    CHARGEBACK_RATE,
    DISPUTE_RATE,
    P50_RISK,
    P90_RISK,
    REFUND_RATE,
    thresholds_for_prompt,
)

from ....components import button, card, lazy_card
from ....components._metric_card import Variant
from ._shared import (
    DECISION_BADGE,
    RISK_LEVEL_BADGE,
    ChecklistMixin,
    render_checklist_row,
    render_review_context_badge,
)
from .risk_signals import render_risk_signals_block

_PAYOUT_STATUS_DOTS = {
    PayoutAccountStatus.ready: "bg-success",
    PayoutAccountStatus.under_review: "bg-warning",
    PayoutAccountStatus.incomplete: "bg-warning",
    PayoutAccountStatus.paused: "bg-error",
}


class OverviewSection(ChecklistMixin):
    """Render the overview section with AI review as the primary content."""

    def __init__(
        self,
        organization: Organization,
        orders_count: int = 0,
        unrefunded_orders_count: int = 0,
        agent_report: AnyAgentReport | None = None,
        agent_reviewed_at: datetime | None = None,
        human_feedback: OrganizationReviewFeedback | None = None,
        has_open_appeal_case: bool = False,
        risk_signals: Sequence[OrganizationRiskSignal] = (),
        shared_organizations: Sequence[Organization] = (),
        organization_domains: Sequence[OrganizationDomain] = (),
        support_email: OrganizationEmail | None = None,
    ) -> None:
        self.org = organization
        self.orders_count = orders_count
        self.unrefunded_orders_count = unrefunded_orders_count
        self.agent_report = agent_report
        self.agent_reviewed_at = agent_reviewed_at
        self.human_feedback = human_feedback
        self.has_open_appeal_case = has_open_appeal_case
        self.risk_signals = risk_signals
        self.shared_organizations = shared_organizations
        self.organization_domains = organization_domains
        self.support_email = support_email

    # ------------------------------------------------------------------
    # Full-width: Organization Review card (primary content)
    # ------------------------------------------------------------------

    @staticmethod
    def _render_dimension_card(dim: DimensionAssessment) -> None:
        """Render a single dimension with risk-level visual accent."""
        name = dim.dimension.value.replace("_", " ").title()
        risk = dim.risk_level.value
        badge_class = RISK_LEVEL_BADGE.get(risk, "badge-ghost")

        # Left border accent: red for HIGH, yellow for MEDIUM, none for LOW
        border_accent = {
            "HIGH": "border-l-4 border-l-error",
            "MEDIUM": "border-l-4 border-l-warning",
            "LOW": "",
        }.get(risk, "")

        with tag.div(classes=f"border border-base-200 rounded p-3 {border_accent}"):
            with tag.div(classes="flex items-center justify-between mb-1"):
                with tag.span(classes="text-sm font-medium"):
                    text(name)
                with tag.div(classes="flex items-center gap-2"):
                    with tag.div(classes=f"badge badge-sm {badge_class}"):
                        text(risk)
                    with tag.span(classes="text-xs text-base-content/60"):
                        text(f"{dim.confidence:.0%}")

            if dim.findings:
                with tag.ul(classes="list-disc list-inside text-xs space-y-0.5 mt-1"):
                    for finding in dim.findings:
                        with tag.li():
                            text(finding)

    @contextlib.contextmanager
    def organization_review_card(self, request: Request) -> Generator[None]:
        """Full-width AI review card — the primary decision content."""

        with card(bordered=True):
            if self.has_open_appeal_case:
                support_case_url = (
                    str(
                        request.url_for(
                            "organizations:detail", organization_id=self.org.id
                        )
                    )
                    + "?section=support_case"
                )
                with tag.a(
                    href=support_case_url,
                    classes="mb-4 flex items-center justify-between gap-3 "
                    "rounded-lg border border-warning/40 bg-warning/5 px-4 py-3 "
                    "hover:bg-warning/10 transition-colors",
                ):
                    with tag.span(classes="flex items-center gap-2.5 min-w-0"):
                        with tag.span(classes="icon-message-square text-warning"):
                            pass
                        with tag.span(
                            classes="text-sm font-medium text-base-content/60"
                        ):
                            text("Human-review support case")
                    with tag.span(
                        classes="flex items-center gap-1 flex-none "
                        "text-sm text-base-content/60"
                    ):
                        text("View case")
                        with tag.span(classes="icon-arrow-right text-xs"):
                            pass

            # --- No agent report: show fallback from org.review ---
            if self.agent_report is None:
                if self.org.review:
                    review = self.org.review

                    # Header with timestamp
                    with tag.div(classes="flex items-center justify-between mb-4"):
                        with tag.h2(classes="text-lg font-bold"):
                            text("Organization Review")
                        if review.validated_at:
                            with tag.span(classes="text-xs text-base-content/60"):
                                text(review.validated_at.strftime("%Y-%m-%d %H:%M UTC"))

                    # Verdict badge + risk score
                    with tag.div(classes="flex items-center gap-4 mb-4"):
                        verdict_str = (
                            review.verdict.value
                            if hasattr(review.verdict, "value")
                            else str(review.verdict or "N/A")
                        )
                        fallback_badge = (
                            "badge-error" if verdict_str == "FAIL" else "badge-neutral"
                        )
                        with tag.div(classes=f"badge {fallback_badge} badge-lg"):
                            text(verdict_str)

                        if review.risk_score is not None:
                            with tag.div(classes="flex items-center gap-1"):
                                with tag.span(classes="text-sm text-base-content/60"):
                                    text("Risk:")
                                with tag.span(classes="text-sm font-semibold"):
                                    text(f"{float(review.risk_score):.0f}/100")

                    # Assessment reason (as summary paragraph)
                    if review.reason:
                        with tag.p(classes="text-sm mb-4"):
                            text(review.reason)

                    # Violated sections (inline comma-separated)
                    if review.violated_sections:
                        with tag.div(classes="mb-4"):
                            with tag.span(
                                classes="text-sm font-medium text-base-content/70"
                            ):
                                text("Violated sections: ")
                            with tag.span(classes="text-sm"):
                                text(", ".join(review.violated_sections))

                    # Appeal information
                    if review.appeal_submitted_at:
                        with tag.div(
                            classes="mt-4 p-3 border-l-4 border-base-300 bg-base-100 rounded"
                        ):
                            with tag.div(classes="font-semibold mb-1"):
                                text("Appeal Submitted")
                            if review.appeal_reason:
                                with tag.div(classes="text-sm text-base-content/70"):
                                    text(review.appeal_reason)
                            if review.appeal_reviewed_at:
                                with tag.div(classes="mt-2 text-sm"):
                                    with tag.span(classes="font-semibold"):
                                        text(f"Decision: {review.appeal_decision}")

                    # Model info
                    if review.model_used:
                        with tag.div(
                            classes="flex flex-wrap gap-3 text-xs text-base-content/60 pt-3 border-t border-base-200"
                        ):
                            with tag.span():
                                text(f"Model: {review.model_used}")

                    # Organization details snapshot (collapsible)
                    if review.organization_details_snapshot:
                        with tag.details(classes="mt-4"):
                            with tag.summary(
                                classes="text-xs text-base-content/60 cursor-pointer hover:text-base-content"
                            ):
                                text("View data snapshot used for this review")
                            with tag.pre(
                                classes="text-xs bg-base-200 p-4 rounded mt-2 overflow-x-auto max-h-96 overflow-y-auto"
                            ):
                                text(
                                    json.dumps(
                                        review.organization_details_snapshot,
                                        indent=2,
                                        default=str,
                                    )
                                )
                else:
                    with tag.div(
                        classes="flex flex-wrap items-center justify-between gap-3"
                    ):
                        with tag.div(classes="flex items-center gap-3"):
                            with tag.div(
                                classes="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-base-200 bg-base-200/40"
                            ):
                                with tag.span(
                                    classes="icon-sparkles text-[15px] text-base-content/70"
                                ):
                                    pass
                            with tag.div(classes="flex flex-col"):
                                with tag.span(classes="text-sm font-medium"):
                                    text("AI Review")
                                with tag.span(classes="text-xs text-base-content/50"):
                                    text("No automated review run yet")
                        with tag.button(
                            type="button",
                            classes="btn btn-sm btn-ghost h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/80 hover:bg-base-200/60",
                            hx_post=str(
                                request.url_for(
                                    "organizations:run_review_agent",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_confirm="Run organization review agent?",
                        ):
                            text("Run Review")

                render_risk_signals_block(self.risk_signals)

                yield
                return

            # --- Agent report present ---
            ar = self.agent_report
            review_report = ar.report
            usage = ar.usage

            # Header with timestamp
            with tag.div(classes="flex items-center justify-between mb-4"):
                with tag.div(classes="flex items-center gap-2"):
                    with tag.h2(classes="text-lg font-bold"):
                        text("Organization Review")
                    render_review_context_badge(ar.review_type)
                if self.agent_reviewed_at:
                    with tag.span(classes="text-xs text-base-content/60"):
                        text(self.agent_reviewed_at.strftime("%Y-%m-%d %H:%M UTC"))

            # Verdict + risk level — prominent inline
            has_missing = bool(self.missing_items)
            with tag.div(classes="flex flex-wrap items-center gap-x-4 gap-y-2 mb-4"):
                verdict = review_report.verdict.value
                if verdict == ReviewVerdict.APPROVE.value and has_missing:
                    badge_class = "badge-neutral"
                    display_verdict = "APPROVE (checklist incomplete)"
                elif verdict == ReviewVerdict.DENY.value:
                    badge_class = "badge-error"
                    display_verdict = verdict
                else:
                    badge_class = "badge-neutral"
                    display_verdict = verdict
                with tag.div(classes="flex items-center gap-1 whitespace-nowrap"):
                    with tag.span(classes="text-sm text-base-content/60"):
                        text("AI Verdict:")
                    with tag.div(classes=f"badge {badge_class} badge-sm"):
                        text(display_verdict)

                risk_level = review_report.overall_risk_level.value
                risk_badge_class = RISK_LEVEL_BADGE.get(risk_level, "badge-ghost")
                with tag.div(classes="flex items-center gap-1 whitespace-nowrap"):
                    with tag.span(classes="text-sm text-base-content/60"):
                        text("AI Risk:")
                    with tag.div(classes=f"badge {risk_badge_class} badge-sm"):
                        text(risk_level)

                if self.human_feedback and self.human_feedback.decision:
                    decision = self.human_feedback.decision.value
                    decision_badge_class = DECISION_BADGE.get(decision, "badge-ghost")
                    with tag.div(classes="flex items-center gap-1 whitespace-nowrap"):
                        with tag.span(classes="text-sm text-base-content/60"):
                            text("Human Decision:")
                        with tag.div(classes=f"badge {decision_badge_class} badge-sm"):
                            text(decision)

            # Summary
            if review_report.summary:
                with tag.p(classes="text-sm mb-4"):
                    text(review_report.summary)

            # Violated sections
            if review_report.violated_sections:
                with tag.div(classes="mb-4"):
                    with tag.span(classes="text-sm font-medium text-base-content/70"):
                        text("Violated sections: ")
                    with tag.span(classes="text-sm"):
                        text(", ".join(review_report.violated_sections))

            # Dimensions — sorted by risk (HIGH first), 1 per row
            if review_report.dimensions:
                risk_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
                sorted_dims = sorted(
                    review_report.dimensions,
                    key=lambda d: risk_order.get(d.risk_level.value, 3),
                )

                elevated = [
                    d for d in sorted_dims if d.risk_level.value in ("HIGH", "MEDIUM")
                ]
                low = [d for d in sorted_dims if d.risk_level.value == "LOW"]

                with tag.div(classes="mb-4"):
                    with tag.h3(classes="text-sm font-bold mb-3"):
                        text("Dimension Breakdown")

                    if elevated:
                        with tag.div(classes="space-y-3 mb-3"):
                            for dim in elevated:
                                self._render_dimension_card(dim)

                    if low:
                        if elevated:
                            with tag.details():
                                with tag.summary(
                                    classes="text-xs text-base-content/60 cursor-pointer hover:text-base-content mb-2"
                                ):
                                    text(
                                        f"{len(low)} low-risk dimension{'s' if len(low) != 1 else ''}"
                                    )
                                with tag.div(classes="space-y-3"):
                                    for dim in low:
                                        self._render_dimension_card(dim)
                        else:
                            with tag.div(classes="space-y-3"):
                                for dim in low:
                                    self._render_dimension_card(dim)

            render_risk_signals_block(self.risk_signals)

            # Appeal information
            if self.org.review and self.org.review.appeal_submitted_at:
                review = self.org.review
                with tag.div(
                    classes="mt-4 p-3 border-l-4 border-base-300 bg-base-100 rounded"
                ):
                    with tag.div(classes="font-semibold mb-1"):
                        text("Appeal Submitted")
                    if review.appeal_reason:
                        with tag.div(classes="text-sm text-base-content/70"):
                            text(review.appeal_reason)
                    if review.appeal_reviewed_at:
                        with tag.div(classes="mt-2 text-sm"):
                            with tag.span(classes="font-semibold"):
                                text(f"Decision: {review.appeal_decision}")

            # Usage info
            total_tokens = usage.total_tokens
            cost = usage.estimated_cost_usd
            model_used = ar.model_used
            duration = ar.duration_seconds
            if total_tokens or cost or model_used:
                with tag.div(
                    classes="flex flex-wrap gap-3 text-xs text-base-content/60 pt-3 border-t border-base-200"
                ):
                    if model_used:
                        with tag.span():
                            text(f"Model: {model_used}")
                    if total_tokens:
                        with tag.span():
                            text(f"Tokens: {total_tokens:,}")
                    if cost is not None:
                        with tag.span():
                            text(f"Cost: ${cost:.4f}")
                    if duration:
                        with tag.span():
                            text(f"Duration: {duration:.1f}s")

            # Data snapshot (collapsible)
            snapshot_data = ar.data_snapshot.model_dump(mode="json")
            with tag.details(classes="mt-4"):
                with tag.summary(
                    classes="text-xs text-base-content/60 cursor-pointer hover:text-base-content"
                ):
                    text("View data snapshot used for this review")
                with tag.pre(
                    classes="text-xs bg-base-200 p-4 rounded mt-2 overflow-x-auto max-h-96 overflow-y-auto"
                ):
                    text(json.dumps(snapshot_data, indent=2, default=str))

            yield

    # ------------------------------------------------------------------
    # Payment Metrics card
    # ------------------------------------------------------------------

    @staticmethod
    def _to_variant(level: str) -> Variant:
        """Map threshold evaluation result to UI variant."""
        _map: dict[str, Variant] = {"ok": "default", "warn": "warning", "crit": "error"}
        return _map[level]

    @contextlib.contextmanager
    def payment_card(
        self, payment_stats: dict[str, int | float] | None = None
    ) -> Generator[None]:
        """Render payment statistics card with KPI tiles and health rates."""

        with card(bordered=True):
            with tag.div(classes="mb-5 flex items-center justify-between"):
                with tag.h2(classes="text-sm font-medium"):
                    text("Payment Metrics")
                with tag.div(
                    classes="tooltip tooltip-left before:whitespace-pre-line before:text-left before:max-w-xs",
                    data_tip=thresholds_for_prompt(),
                ):
                    with tag.span(
                        classes="cursor-help rounded-md border border-base-200 px-2 py-0.5 text-[11px] text-base-content/50 hover:text-base-content"
                    ):
                        text("Thresholds")

            if not payment_stats:
                with tag.p(classes="text-xs text-base-content/50"):
                    text("No payment data available.")
            else:
                # 2x2 Executive KPI Tiles
                kpis = [
                    (
                        "Current Balance",
                        f"${payment_stats.get('account_balance', 0) / 100:,.2f}",
                    ),
                    (
                        "Total Volume",
                        f"${payment_stats.get('total_amount', 0) / 100:,.2f}",
                    ),
                    (
                        "Net Amount",
                        f"${payment_stats.get('total_net_amount', 0) / 100:,.2f}",
                    ),
                    (
                        "Payments",
                        str(payment_stats.get("payment_count", 0)),
                    ),
                ]
                with tag.div(classes="mb-5 grid grid-cols-2 gap-3"):
                    for kpi_label, kpi_val in kpis:
                        with tag.div(
                            classes="rounded-xl border border-base-200/70 bg-base-200/20 px-3.5 py-3"
                        ):
                            with tag.div(
                                classes="text-[11px] text-base-content/50 mb-1"
                            ):
                                text(kpi_label)
                            with tag.div(
                                classes="font-mono text-base font-medium tracking-tight tabular-nums"
                            ):
                                text(kpi_val)

                with tag.div(classes="divide-y divide-base-200/60"):
                    held_count = int(payment_stats.get("held_payout_count", 0))
                    held_amount = int(payment_stats.get("held_payout_amount", 0))
                    if held_count > 0 or held_amount > 0:
                        self._payment_line(
                            "Held Payouts",
                            f"${held_amount / 100:,.2f}",
                            variant="warning",
                            detail=f"{held_count} held",
                        )

                    next_review_threshold = payment_stats.get("next_review_threshold")
                    if next_review_threshold:
                        self._payment_line(
                            "Next Review Threshold",
                            f"${next_review_threshold / 100:,.0f}",
                        )

                    auth_rate = payment_stats.get("auth_rate", 100)
                    failed_count = payment_stats.get("failed_count", 0)
                    self._payment_line(
                        "Auth Rate",
                        f"{auth_rate:.1f}%",
                        variant=self._to_variant(AUTH_RATE.evaluate(auth_rate)),
                        detail=f"{failed_count} failed",
                    )

                    refund_rate = payment_stats.get("refund_rate", 0)
                    self._payment_line(
                        "Refund Rate",
                        f"{refund_rate:.1f}%",
                        variant=self._to_variant(REFUND_RATE.evaluate(refund_rate)),
                        detail=f"${payment_stats.get('refunds_amount', 0) / 100:,.2f}",
                    )

                    dispute_rate = payment_stats.get("dispute_rate", 0)
                    self._payment_line(
                        "Dispute Rate",
                        f"{dispute_rate:.2f}%",
                        variant=self._to_variant(DISPUTE_RATE.evaluate(dispute_rate)),
                        detail=f"{payment_stats.get('dispute_count', 0)} · ${payment_stats.get('dispute_amount', 0) / 100:,.2f}",
                    )

                    self._payment_line(
                        "ChargebackStop",
                        str(payment_stats.get("chargeback_stop_count", 0)),
                        detail="prevented",
                    )

                    chargeback_rate = payment_stats.get("chargeback_rate", 0)
                    self._payment_line(
                        "Chargeback Rate",
                        f"{chargeback_rate:.2f}%",
                        variant=self._to_variant(
                            CHARGEBACK_RATE.evaluate(chargeback_rate)
                        ),
                        detail=f"{payment_stats.get('chargeback_count', 0)} lost · ${payment_stats.get('chargeback_amount', 0) / 100:,.2f}",
                    )

                    risk_scores_count = payment_stats.get("risk_scores_count", 0)
                    if risk_scores_count > 0:
                        p50_risk = payment_stats.get("p50_risk", 0)
                        p90_risk = payment_stats.get("p90_risk", 0)
                        self._payment_line(
                            "P50 Risk",
                            f"{p50_risk:.0f}",
                            variant=self._to_variant(P50_RISK.evaluate(p50_risk)),
                            detail=f"median of {risk_scores_count}",
                        )
                        self._payment_line(
                            "P90 Risk",
                            f"{p90_risk:.0f}",
                            variant=self._to_variant(P90_RISK.evaluate(p90_risk)),
                            detail="90th pctl",
                        )

            yield

    @staticmethod
    def _payment_line(
        label: str,
        value: str,
        *,
        variant: Variant = "default",
        detail: str | None = None,
    ) -> None:
        """Render a single compact metric line with subtle alert tint."""
        row_bg: dict[Variant, str] = {
            "default": "",
            "success": "",
            "warning": "bg-warning/5 px-2 -mx-2 rounded-lg",
            "error": "bg-error/10 px-2 -mx-2 rounded-lg",
            "info": "",
        }

        with tag.div(
            classes=f"flex items-center justify-between py-2.5 text-xs {row_bg[variant]}"
        ):
            with tag.div(classes="flex items-center gap-2 min-w-0"):
                with tag.span(classes="text-base-content/70 truncate"):
                    text(label)
                if detail:
                    with tag.span(
                        classes="text-[11px] text-base-content/40 truncate"
                    ):
                        text(detail)

            val_color = (
                "text-error font-medium"
                if variant == "error"
                else "text-warning font-medium"
                if variant == "warning"
                else "text-base-content/90 font-medium"
            )
            with tag.span(classes=f"font-mono tabular-nums {val_color}"):
                text(value)

    # ------------------------------------------------------------------
    # Setup & Checklist card
    # ------------------------------------------------------------------

    @contextlib.contextmanager
    def setup_checklist_card(
        self, request: Request, setup_data: dict[str, int | bool] | None = None
    ) -> Generator[None]:
        """Merged setup mini-grid + clean account checklist."""
        with card(bordered=True):
            with tag.h2(classes="text-sm font-medium mb-4"):
                text("Setup & Checklist")

            if not setup_data:
                with tag.p(classes="text-xs text-base-content/50 mb-4"):
                    text("Setup metrics not available.")
            else:
                payment_ready = bool(setup_data.get("payment_ready", False))
                metrics = [
                    ("Payments", "Ready" if payment_ready else "Not ready"),
                    ("Products", str(setup_data.get("products_count", 0))),
                    ("Checkouts", str(setup_data.get("checkout_links_count", 0))),
                    (
                        "Benefits",
                        f"{setup_data.get('enabled_benefits_count', 0)}/{setup_data.get('benefits_count', 0)}",
                    ),
                    ("Webhooks", str(setup_data.get("webhooks_count", 0))),
                    ("API Keys", str(setup_data.get("api_keys_count", 0))),
                ]

                with tag.div(classes="grid grid-cols-3 gap-2.5"):
                    for label, value in metrics:
                        with tag.div(
                            classes="rounded-xl border border-base-200/70 bg-base-200/20 px-3 py-2.5"
                        ):
                            with tag.div(
                                classes="text-[11px] text-base-content/45 mb-0.5"
                            ):
                                text(label)
                            val_cls = (
                                "text-success font-medium"
                                if label == "Payments" and payment_ready
                                else "text-base-content/90 font-medium"
                            )
                            with tag.div(classes=f"font-mono text-xs {val_cls}"):
                                text(value)

            self._render_checklist(request)

            yield

    # ------------------------------------------------------------------
    # Organization Profile card
    # ------------------------------------------------------------------

    @contextlib.contextmanager
    def organization_profile_card(self, request: Request) -> Generator[None]:
        """Org profile: website, details, social links."""
        with card(bordered=True):
            with tag.div(classes="mb-4 flex items-center justify-between"):
                with tag.h2(classes="text-sm font-medium"):
                    text("Profile")
                with tag.button(
                    type="button",
                    classes="text-xs text-base-content/55 hover:text-base-content transition-colors cursor-pointer",
                    hx_get=str(
                        request.url_for(
                            "organizations:edit_details",
                            organization_id=self.org.id,
                        )
                    ),
                    hx_target="#modal",
                ):
                    text("Edit")

            has_content = False

            if self.org.website:
                has_content = True
                with tag.div(classes="mb-4"):
                    with tag.div(
                        classes="text-[11px] uppercase tracking-wider text-base-content/45 mb-1"
                    ):
                        text("Website")
                    with tag.a(
                        href=str(self.org.website),
                        target="_blank",
                        rel="noopener noreferrer",
                        classes="text-xs text-base-content/90 hover:underline break-all",
                    ):
                        text(str(self.org.website))

            if hasattr(self.org, "details") and self.org.details:
                details = self.org.details

                for key, label in (
                    ("about", "About"),
                    ("product_description", "Product Description"),
                    ("intended_use", "Intended Use"),
                ):
                    if details.get(key):
                        has_content = True
                        with tag.div(classes="mb-4 last:mb-0"):
                            with tag.div(
                                classes="text-[11px] uppercase tracking-wider text-base-content/45 mb-1"
                            ):
                                text(label)
                            with tag.div(
                                classes="text-xs leading-relaxed text-base-content/80 whitespace-pre-wrap"
                            ):
                                text(details[key])

            socials = self.org.socials or []
            if socials:
                has_content = True
                with tag.div(
                    classes="pt-3.5 mt-3.5 border-t border-base-200/70"
                    if has_content
                    else ""
                ):
                    with tag.div(
                        classes="text-[11px] uppercase tracking-wider text-base-content/45 mb-2"
                    ):
                        text("Socials")
                    with tag.div(classes="divide-y divide-base-200/60"):
                        for social in socials:
                            platform = social.get("platform", "").title()
                            url = social.get("url", "")
                            if platform and url:
                                with tag.div(
                                    classes="flex items-center justify-between py-2 text-xs"
                                ):
                                    with tag.span(
                                        classes="text-base-content/60 capitalize"
                                    ):
                                        text(platform)
                                    with tag.a(
                                        href=url,
                                        target="_blank",
                                        rel="noopener noreferrer",
                                        classes="font-mono text-base-content/85 hover:underline truncate max-w-[200px]",
                                    ):
                                        text(url)

            if not has_content and not socials:
                with tag.p(classes="text-xs text-base-content/45"):
                    text("No profile information yet.")

            yield

    def _render_checklist(self, request: Request) -> None:
        """Render the account checklist rows."""
        with tag.div(classes="pt-5 mt-5 border-t border-base-200/70"):
            with tag.h3(
                classes="text-[11px] font-medium uppercase tracking-wider text-base-content/45 mb-2"
            ):
                text("Account Checklist")

            with tag.div():
                render_checklist_row(
                    "Support Email",
                    self.has_email,
                    self.org.email if self.has_email else None,
                    self._support_email_badge() if self.has_email else None,
                )
                if self.has_email and not self._support_email_verified():
                    with tag.div(classes="flex justify-end"):
                        with button(
                            size="xs",
                            outline=True,
                            hx_post=str(
                                request.url_for(
                                    "organizations:verify_support_email",
                                    organization_id=self.org.id,
                                )
                            ),
                            hx_confirm=f"Mark {self.org.email} as verified?",
                        ):
                            text("Verify support email")

                render_checklist_row(
                    "Website URL",
                    self.has_website,
                    self.org.website if self.has_website else None,
                    self._website_domain_badge() if self.has_website else None,
                )

                if self.has_socials:
                    social_count = len(self.org.socials)
                    render_checklist_row(
                        "Social Media",
                        True,
                        f"{social_count} link{'s' if social_count != 1 else ''}",
                    )
                else:
                    render_checklist_row("Social Media", False, None)

                # Test Sales — dot color based on unrefunded orders
                # Green: no orders, or all refunded
                # Yellow: 1 unrefunded order
                # Red: multiple unrefunded orders
                if self.unrefunded_orders_count == 0:
                    dot_class = "bg-success"
                elif self.unrefunded_orders_count == 1:
                    dot_class = "bg-warning"
                else:
                    dot_class = "bg-error"

                with tag.div(
                    classes="flex items-center justify-between py-2.5 border-b border-base-200/60 text-xs"
                ):
                    with tag.div(classes="flex items-center gap-2"):
                        with tag.span(
                            classes=f"h-1.5 w-1.5 rounded-full {dot_class} inline-block"
                        ):
                            pass
                        with tag.span(classes="text-base-content/75"):
                            text("Test Sales")
                    with tag.span(classes="font-mono text-base-content/85"):
                        text(
                            f"{self.orders_count} order{'s' if self.orders_count != 1 else ''}"
                        )

                if self.unrefunded_orders_count > 0:
                    with tag.div(
                        classes="mt-2 p-3 bg-warning/10 border border-warning/30 rounded text-sm"
                    ):
                        text(
                            f"{self.unrefunded_orders_count} unrefunded order{'s' if self.unrefunded_orders_count != 1 else ''} — should be auto-refunded before approval."
                        )

                self._render_payout_account_row()
                self._render_shared_payout_account_row(request)

    def _support_email_verified(self) -> bool:
        current = self.support_email
        return (
            current is not None
            and current.verified_at is not None
            and current.email == self.org.email
        )

    def _support_email_badge(self) -> tuple[str, str, str | None]:
        if self._support_email_verified():
            return "Verified", "badge-success", None
        return "Not verified", "badge-ghost", None

    def _website_domain_badge(self) -> tuple[str, str, str | None]:
        host = urlparse(self.org.website or "").hostname or ""
        verified = [d.domain for d in self.organization_domains if d.verified_at]
        pending = [d.domain for d in self.organization_domains if not d.verified_at]

        lost_at = max(
            (
                d.verification_lost_at
                for d in self.organization_domains
                if d.verification_lost_at and is_on_verified_domain(host, [d.domain])
            ),
            default=None,
        )

        if is_on_verified_domain(host, verified):
            return "Verified", "badge-success", None
        if lost_at is not None:
            return f"Lost on {lost_at.strftime('%Y-%m-%d')}", "badge-error", None
        if is_on_verified_domain(host, pending):
            return "Pending verification", "badge-warning", None
        if verified:
            return "Other domain verified", "badge-warning", ", ".join(verified)
        return "Not verified", "badge-ghost", None

    def _render_payout_account_row(self) -> None:
        """Payout status with Stripe's raw `disabled_reason`.

        The merchant only ever sees a generic message for the paused reasons, so
        this is the one place the actual reason is readable.
        """
        payout_account = self.org.payout_account

        if payout_account is None:
            render_checklist_row("Payout Account", False, None)
            return

        status = payout_account.status
        dot_class = _PAYOUT_STATUS_DOTS[status]
        requirements = payout_account.data.get("requirements") or {}
        disabled_reason = requirements.get("disabled_reason")

        value = status.value.replace("_", " ").capitalize()
        if disabled_reason:
            value = f"{value} — {disabled_reason}"

        with tag.div(
            classes="flex items-center justify-between py-2.5 border-b border-base-200/60 text-xs"
        ):
            with tag.div(classes="flex items-center gap-2"):
                with tag.span(
                    classes=f"h-1.5 w-1.5 rounded-full {dot_class} inline-block"
                ):
                    pass
                with tag.span(classes="text-base-content/75"):
                    text("Payout Account")
            with tag.span(classes="font-mono text-base-content/85"):
                text(value)

    def _render_shared_payout_account_row(self, request: Request) -> None:
        """Whether the payout account also serves other organizations.

        Stripe requires one connected account per website. Sharing is blocked
        for new organizations, so what is left is history: ask the merchant to
        move to their own account while reviewing them.
        """
        if self.org.payout_account is None:
            return

        shared = self.shared_organizations
        dot_class = "bg-warning" if shared else "bg-success"

        with tag.div(classes="flex items-center justify-between py-2"):
            with tag.div(classes="flex items-center gap-2"):
                with tag.span(
                    classes=f"w-2.5 h-2.5 rounded-full {dot_class} inline-block"
                ):
                    pass
                with tag.span(classes="text-sm font-medium"):
                    text("Dedicated Payout Account")
            with tag.span(classes="text-sm"):
                if shared:
                    text(
                        f"Shared with {len(shared)} "
                        f"organization{'s' if len(shared) != 1 else ''}"
                    )
                else:
                    text("Yes")

        if shared:
            with tag.div(classes="flex flex-wrap gap-2 pb-2 border-b border-base-200"):
                for organization in shared:
                    with tag.a(
                        href=str(
                            request.url_for(
                                "organizations:detail",
                                organization_id=organization.id,
                            )
                        ),
                        classes="badge badge-sm badge-warning",
                    ):
                        text(organization.slug)

    # ------------------------------------------------------------------
    # Main render: AI review first, then supporting evidence
    # ------------------------------------------------------------------

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        payment_metrics_url = str(
            request.url_for(
                "organizations:overview_payment_metrics", organization_id=self.org.id
            )
        )
        setup_checklist_url = str(
            request.url_for(
                "organizations:overview_setup_checklist", organization_id=self.org.id
            )
        )

        with tag.div(classes="flex flex-col gap-5"):
            with self.organization_review_card(request):
                pass

            with tag.div(classes="grid grid-cols-1 xl:grid-cols-2 gap-5 items-stretch"):
                with tag.div(classes="min-w-0"):
                    lazy_card(title="Payment Metrics", url=payment_metrics_url)

                with tag.div(classes="min-w-0"):
                    lazy_card(title="Setup & Checklist", url=setup_checklist_url)

            with self.organization_profile_card(request):
                pass

            yield


__all__ = ["OverviewSection"]
