"""Reviews section showing agent reviews and associated feedback for an organization."""

import contextlib
import json
from collections.abc import Generator, Sequence

from fastapi import Request
from tagflow import tag, text

from repalis.models import Organization
from repalis.models.organization_agent_review import OrganizationAgentReview
from repalis.models.organization_risk_signal import OrganizationRiskSignal
from repalis.organization_review.schemas import AUP_SECTION_LABELS, ActorType

from ....components import card
from ._shared import (
    DECISION_BADGE,
    RISK_LEVEL_BADGE,
    VERDICT_BADGE,
    render_dimension,
    render_review_context_badge,
)
from .risk_signals import render_flagged_names_card, render_risk_signals_card


class ReviewsSection:
    """Render the reviews section with agent reviews and their feedback."""

    def __init__(
        self,
        organization: Organization,
        agent_reviews: Sequence[OrganizationAgentReview],
        risk_signals: Sequence[OrganizationRiskSignal],
        flagged_names: Sequence[OrganizationRiskSignal] = (),
    ) -> None:
        self.org = organization
        self.flagged_names = flagged_names
        self.agent_reviews = agent_reviews
        self.risk_signals = risk_signals

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        """Render the reviews section."""
        with tag.div(classes="flex flex-col gap-5"):
            render_risk_signals_card(self.risk_signals)
            render_flagged_names_card(request, self.org, self.flagged_names)

            with card(bordered=True):
                with tag.div(classes="mb-5 flex items-center justify-between gap-3"):
                    with tag.div(classes="flex items-center gap-2.5"):
                        with tag.h2(classes="text-sm font-medium"):
                            text("Review History")
                        with tag.span(classes="text-xs text-base-content/45"):
                            text(
                                f"{len(self.agent_reviews)} review{'s' if len(self.agent_reviews) != 1 else ''}"
                            )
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
                        with tag.span(classes="icon-sparkles text-[13px] opacity-70"):
                            pass
                        text("Run Review")

                if not self.agent_reviews:
                    with tag.div(
                        classes="py-10 text-center text-xs text-base-content/45"
                    ):
                        text("No automated reviews recorded yet.")
                else:
                    with tag.div(classes="flex flex-col gap-4"):
                        for review in self.agent_reviews:
                            self._render_review_card(review)

            yield

    def _render_review_card(self, review: OrganizationAgentReview) -> None:
        """Render a single agent review card with AI verdict and human decision."""
        parsed = review.parsed_report
        report = parsed.report
        feedbacks = review.review_feedbacks
        human_feedback = next(
            (fb for fb in feedbacks if fb.actor_type == ActorType.HUMAN), None
        )

        with tag.div(
            classes="overflow-hidden rounded-xl border border-base-200/80 bg-base-100"
        ):
            with tag.div(
                classes="flex flex-wrap items-center justify-between gap-2 border-b border-base-200/60 bg-base-200/20 px-4 py-2.5"
            ):
                with tag.div(classes="flex items-center gap-2.5"):
                    with tag.span(
                        classes="font-mono text-xs font-medium text-base-content/85"
                    ):
                        text(review.reviewed_at.strftime("%Y-%m-%d %H:%M UTC"))
                    render_review_context_badge(parsed.review_type)
                with tag.span(classes="font-mono text-[11px] text-base-content/45"):
                    text(review.model_used)

            with tag.div(
                classes="grid grid-cols-1 gap-5 border-b border-base-200/60 px-4 py-3.5 sm:grid-cols-2"
            ):
                with tag.div():
                    with tag.div(
                        classes="mb-2 text-[11px] font-medium uppercase tracking-wider text-base-content/45"
                    ):
                        text("AI Verdict")
                    with tag.div(classes="flex flex-wrap items-center gap-2"):
                        verdict_val = report.verdict.value
                        badge_class = VERDICT_BADGE.get(verdict_val, "badge-ghost")
                        with tag.span(classes=f"badge badge-sm {badge_class}"):
                            text(verdict_val)

                        risk_val = report.overall_risk_level.value
                        risk_badge = RISK_LEVEL_BADGE.get(risk_val, "badge-ghost")
                        with tag.span(classes=f"badge badge-xs {risk_badge}"):
                            text(f"Risk: {risk_val}")

                        if report.overall_risk_score is not None:
                            with tag.span(
                                classes="font-mono text-xs text-base-content/55"
                            ):
                                text(f"{report.overall_risk_score:.2f}")

                with tag.div():
                    with tag.div(
                        classes="mb-2 text-[11px] font-medium uppercase tracking-wider text-base-content/45"
                    ):
                        text("Human Decision")
                    if human_feedback:
                        with tag.div(classes="flex flex-wrap items-center gap-2"):
                            if human_feedback.decision:
                                decision_badge = DECISION_BADGE.get(
                                    human_feedback.decision, "badge-ghost"
                                )
                                with tag.span(
                                    classes=f"badge badge-sm {decision_badge}"
                                ):
                                    text(human_feedback.decision)

                            reviewer = human_feedback.backoffice_reviewer
                            if reviewer is not None:
                                with tag.span(
                                    classes="font-mono text-xs text-base-content/60"
                                ):
                                    text(reviewer.email)

                            with tag.span(
                                classes="font-mono text-[11px] text-base-content/40"
                            ):
                                text(
                                    human_feedback.created_at.strftime("%Y-%m-%d %H:%M")
                                )

                        if human_feedback.reason:
                            with tag.p(
                                classes="mt-1.5 whitespace-pre-wrap text-xs text-base-content/70"
                            ):
                                text(human_feedback.reason)

                        if human_feedback.violated_aup_section:
                            with tag.div(classes="mt-1.5 text-xs"):
                                with tag.span(classes="font-medium text-error"):
                                    text("Violated AUP: ")
                                with tag.span(classes="text-base-content/70"):
                                    text(
                                        AUP_SECTION_LABELS.get(
                                            human_feedback.violated_aup_section,
                                            human_feedback.violated_aup_section.value,
                                        )
                                    )
                    else:
                        with tag.span(classes="text-xs text-base-content/40"):
                            text("Pending human decision")

            if report.summary:
                with tag.div(classes="border-b border-base-200/60 px-4 py-3"):
                    with tag.p(
                        classes="text-xs leading-relaxed text-base-content/80"
                    ):
                        text(report.summary)

            if report.violated_sections:
                with tag.div(
                    classes="border-b border-base-200/60 bg-error/5 px-4 py-2.5 text-xs"
                ):
                    with tag.span(classes="font-medium text-error"):
                        text("Violated: ")
                    with tag.span(classes="text-base-content/80"):
                        text(", ".join(report.violated_sections))

            with tag.details(classes="group"):
                with tag.summary(
                    classes="cursor-pointer px-4 py-2.5 text-xs text-base-content/55 transition-colors hover:text-base-content"
                ):
                    text("View full report details")

                with tag.div(
                    classes="border-t border-base-200/60 bg-base-200/15 px-4 py-4"
                ):
                    if report.dimensions:
                        with tag.div(classes="mb-4"):
                            with tag.h4(
                                classes="mb-2 text-[11px] font-medium uppercase tracking-wider text-base-content/45"
                            ):
                                text("Dimension Breakdown")
                            with tag.div(classes="space-y-2"):
                                for dim in report.dimensions:
                                    render_dimension(dim)

                    with tag.details(classes="mt-3"):
                        with tag.summary(
                            classes="cursor-pointer text-xs text-base-content/55 hover:text-base-content"
                        ):
                            text("View data snapshot")
                        snapshot_data = parsed.data_snapshot.model_dump(mode="json")
                        with tag.pre(
                            classes="mt-2 max-h-64 overflow-x-auto overflow-y-auto rounded-lg border border-base-200/70 bg-base-100 p-3 font-mono text-[11px]"
                        ):
                            text(json.dumps(snapshot_data, indent=2, default=str))


__all__ = ["ReviewsSection"]
