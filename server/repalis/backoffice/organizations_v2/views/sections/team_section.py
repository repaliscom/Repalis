"""Team section with member management."""

import contextlib
from collections.abc import Generator

from fastapi import Request
from tagflow import tag, text

from repalis.config import settings
from repalis.models import Organization
from repalis.models.user import IdentityVerificationStatus
from repalis.models.user_organization import OrganizationRole

from ....components import card


class TeamSection:
    """Render the team section with member management."""

    def __init__(self, organization: Organization):
        self.org = organization

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        """Render the team section."""
        members = (
            list(self.org.members)
            if hasattr(self.org, "members") and self.org.members
            else []
        )

        with tag.div(classes="flex flex-col gap-5"):
            with card(bordered=True):
                with tag.div(classes="mb-4 flex items-center justify-between"):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Team Members")
                    with tag.span(classes="text-xs text-base-content/45"):
                        text(
                            f"{len(members)} member{'s' if len(members) != 1 else ''}"
                        )

                if members:
                    with tag.div(classes="divide-y divide-base-200/60"):
                        for member in members:
                            email = member.user.email or "Unknown"
                            monogram = email[:1].upper() if email else "?"
                            status = member.user.identity_verification_status
                            member_is_owner = member.role == OrganizationRole.owner
                            member_is_verified = (
                                status == IdentityVerificationStatus.verified
                                or settings.is_sandbox()
                            )

                            with tag.div(
                                classes="flex flex-wrap items-center justify-between gap-3 py-3.5 first:pt-1 last:pb-1"
                            ):
                                with tag.div(
                                    classes="flex items-center gap-3.5 min-w-0 flex-1"
                                ):
                                    with tag.div(
                                        classes="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-base-200 bg-base-200/40 text-xs font-medium text-base-content/80"
                                    ):
                                        text(monogram)

                                    with tag.div(classes="flex flex-col gap-0.5 min-w-0"):
                                        with tag.div(
                                            classes="flex items-center gap-2 min-w-0"
                                        ):
                                            with tag.a(
                                                href=str(
                                                    request.url_for(
                                                        "users:get",
                                                        id=member.user_id,
                                                    )
                                                ),
                                                classes="truncate text-sm font-medium text-base-content hover:underline",
                                            ):
                                                text(email)
                                            if member_is_owner:
                                                with tag.span(
                                                    classes="rounded-md border border-base-300/80 bg-base-200/50 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-base-content/80 shrink-0"
                                                ):
                                                    text("Owner")
                                            if (
                                                status
                                                != IdentityVerificationStatus.unverified
                                            ):
                                                badge_cls = (
                                                    "rounded-md border border-warning/30 bg-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-warning shrink-0"
                                                    if status
                                                    == IdentityVerificationStatus.failed
                                                    else "rounded-md border border-success/25 bg-success/10 px-1.5 py-0.5 text-[10px] font-medium text-success shrink-0"
                                                )
                                                with tag.span(classes=badge_cls):
                                                    text(status.get_display_name())

                                        with tag.div(
                                            classes="font-mono text-[11px] text-base-content/45"
                                        ):
                                            joined = f"Joined {member.created_at.strftime('%Y-%m-%d')}"
                                            if member_is_owner:
                                                text(joined)
                                            else:
                                                text(
                                                    f"{member.role.value.capitalize()} · {joined}"
                                                )

                                with tag.div(
                                    classes="flex items-center gap-2 shrink-0"
                                ):
                                    with tag.button(
                                        type="button",
                                        classes="btn btn-sm h-8 rounded-lg border border-base-200 bg-base-100 px-3 text-xs font-normal text-base-content/80 hover:bg-base-200/60",
                                        hx_post=str(
                                            request.url_for(
                                                "backoffice:start_impersonation"
                                            )
                                        ),
                                        hx_vals=f'{{"user_id": "{member.user_id}", "organization_id": "{self.org.id}"}}',
                                        hx_confirm="Are you sure you want to impersonate this user?",
                                    ):
                                        text("Impersonate")

                                    with tag.div(classes="dropdown dropdown-end"):
                                        with tag.button(
                                            type="button",
                                            classes="btn btn-sm btn-ghost h-8 w-8 rounded-lg border border-base-200 bg-base-100 p-0 hover:bg-base-200/60",
                                            **{
                                                "aria-label": "More options",
                                                "tabindex": "0",
                                            },
                                        ):
                                            with tag.span(
                                                classes="icon-ellipsis text-[14px]"
                                            ):
                                                pass
                                        with tag.ul(
                                            classes="dropdown-content menu z-20 mt-1.5 w-48 rounded-xl border border-base-200 bg-base-100 p-1.5 shadow-lg",
                                            tabindex="0",
                                        ):
                                            if (
                                                not member_is_owner
                                                and member_is_verified
                                            ):
                                                with tag.li():
                                                    with tag.a(
                                                        hx_post=str(
                                                            request.url_for(
                                                                "organizations:make_owner",
                                                                organization_id=self.org.id,
                                                                user_id=member.user_id,
                                                            )
                                                        ),
                                                        hx_confirm="Transfer ownership to this user?",
                                                    ):
                                                        text("Make Owner")
                                            with tag.li():
                                                with tag.a(
                                                    hx_delete=str(
                                                        request.url_for(
                                                            "organizations:remove_member",
                                                            organization_id=self.org.id,
                                                            user_id=member.user_id,
                                                        )
                                                    ),
                                                    hx_confirm="Remove this member?",
                                                    classes="text-error",
                                                ):
                                                    text("Remove Member")
                else:
                    with tag.div(
                        classes="py-10 text-center text-xs text-base-content/45"
                    ):
                        text("No team members found.")

                # Compact inline ownership note
                note_parts = [
                    "New owner must already be a member",
                ]
                if not settings.is_sandbox():
                    note_parts.append("identity verified")
                note_parts.append("previous owner becomes admin")
                with tag.div(
                    classes="mt-4 border-t border-base-200/60 pt-3 text-[11px] text-base-content/45"
                ):
                    text(f"Ownership transfer: {' · '.join(note_parts)}.")

            yield


__all__ = ["TeamSection"]
