"""Organization 'Support Cases' tab: the org's support cases (appeals and
disputes), each linking to the shared case detail page."""

import contextlib
from collections.abc import Generator, Sequence

from fastapi import Request
from tagflow import tag, text

from repalis.models import Organization

from ....components import card, dispute_status_badge, needs_action_badge
from ....support_cases.queries import TYPE_LABELS, Row
from ....support_cases.urls import case_detail_url


class SupportCasesListSection:
    """List the organization's support cases with links to their detail page."""

    def __init__(self, organization: Organization, rows: Sequence[Row]) -> None:
        self.org = organization
        self.rows = rows

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        open_count = sum(1 for row in self.rows if row[2])
        with tag.div(classes="flex flex-col gap-5"):
            with card(bordered=True):
                with tag.div(classes="mb-4 flex items-center justify-between gap-3"):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Support Cases")
                    with tag.span(classes="text-xs text-base-content/45"):
                        text(
                            f"{open_count} open · {len(self.rows)} total"
                            if self.rows
                            else "0 cases"
                        )

                if not self.rows:
                    with tag.div(
                        classes="py-10 text-center text-xs text-base-content/45"
                    ):
                        text("No support cases for this organization.")
                else:
                    self._render_table(request)
            yield

    def _render_table(self, request: Request) -> None:
        return_to = (
            f"{request.url_for('organizations:detail', organization_id=self.org.id).path}"
            "?section=support_case"
        )
        with tag.div(
            classes="overflow-x-auto rounded-xl border border-base-200/70"
        ):
            with tag.table(classes="table table-sm w-full"):
                with tag.thead():
                    with tag.tr(
                        classes="border-b border-base-200/70 text-[11px] uppercase tracking-wider text-base-content/45"
                    ):
                        with tag.th(classes="font-medium pl-4"):
                            text("Type")
                        with tag.th(classes="font-medium"):
                            text("Status")
                        with tag.th(classes="font-medium"):
                            text("Assignee")
                        with tag.th(classes="font-medium text-right"):
                            text("Opened")
                        with tag.th(classes="font-medium text-right pr-4"):
                            text("")
                with tag.tbody():
                    for (
                        case,
                        _organization,
                        is_open,
                        assignee_email,
                        awaiting_platform,
                        unread,
                        dispute_status,
                        _evidence_due_by,
                        _evidence_past_due,
                        needs_action,
                    ) in self.rows:
                        case_url = case_detail_url(
                            request, case.id, return_to=return_to
                        )
                        with tag.tr(
                            classes="group cursor-pointer border-b border-base-200/60 last:border-0 transition-colors hover:bg-base-200/25",
                            _=f"on click set window.location to '{case_url}'",
                        ):
                            with tag.td(classes="py-3 pl-4"):
                                link_cls = (
                                    "text-xs font-medium text-base-content hover:underline"
                                    if unread
                                    else "text-xs text-base-content/85 hover:underline"
                                )
                                with tag.a(href=case_url, classes=link_cls):
                                    text(TYPE_LABELS.get(case.type, case.type.value))
                            with tag.td():
                                with tag.div(classes="flex items-center gap-2"):
                                    dot_cls = (
                                        "bg-success"
                                        if is_open
                                        else "bg-base-content/30"
                                    )
                                    with tag.span(
                                        classes="inline-flex items-center gap-1.5 text-xs text-base-content/80"
                                    ):
                                        with tag.span(
                                            classes=f"h-1.5 w-1.5 rounded-full {dot_cls}"
                                        ):
                                            pass
                                        text("Open" if is_open else "Closed")
                                    if dispute_status is not None:
                                        dispute_status_badge(dispute_status)
                                    if needs_action:
                                        needs_action_badge(case.type)
                                    elif awaiting_platform:
                                        with tag.span(
                                            classes="h-1.5 w-1.5 rounded-full bg-warning",
                                            title="Awaiting reply",
                                        ):
                                            pass
                            with tag.td(classes="font-mono text-xs"):
                                if assignee_email:
                                    with tag.span(classes="text-base-content/75"):
                                        text(assignee_email)
                                else:
                                    with tag.span(classes="text-base-content/35"):
                                        text("Unassigned")
                            with tag.td(
                                classes="text-right font-mono text-[11px] text-base-content/50 tabular-nums"
                            ):
                                text(case.created_at.strftime("%b %-d, %Y %H:%M UTC"))
                            with tag.td(classes="pr-4 text-right"):
                                with tag.a(
                                    href=case_url,
                                    classes="inline-flex h-7 w-7 items-center justify-center rounded-lg text-base-content/40 transition-colors group-hover:text-base-content",
                                ):
                                    with tag.span(
                                        classes="icon-arrow-right text-[13px]"
                                    ):
                                        pass


__all__ = ["SupportCasesListSection"]
