"""Files section with file listing and downloads."""

import contextlib
from collections.abc import Generator

from fastapi import Request
from starlette.datastructures import URL
from tagflow import attr, tag, text

from repalis.file.service import file as file_service
from repalis.models import File, Organization

from ....components import card, empty_state


class FilesSection:
    """Render the files section with file listing."""

    def __init__(
        self,
        organization: Organization,
        files: list[File] | None = None,
        page: int = 1,
        limit: int = 10,
        total_count: int = 0,
    ):
        self.org = organization
        self.files = files or []
        self.page = page
        self.limit = limit
        self.total_count = total_count

    def format_file_size(self, size_bytes: int) -> str:
        if size_bytes < 1024:
            return f"{size_bytes} B"
        if size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        if size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"

    def _render_pagination(self, request: Request) -> None:
        start = (self.page - 1) * self.limit + 1
        end = min(self.page * self.limit, self.total_count)

        next_url: URL | None = None
        if end < self.total_count:
            next_url = request.url.replace_query_params(
                **{**request.query_params, "files_page": self.page + 1}
            ).replace(fragment="files")
        previous_url: URL | None = None
        if start > 1:
            previous_url = request.url.replace_query_params(
                **{**request.query_params, "files_page": self.page - 1}
            ).replace(fragment="files")

        with tag.div(
            classes="mt-4 flex items-center justify-between border-t border-base-200/70 pt-3.5"
        ):
            with tag.div(classes="text-xs text-base-content/50 tabular-nums"):
                text(f"Showing {start}–{end} of {self.total_count}")
            with tag.div(classes="join"):
                with tag.a(
                    classes="join-item btn btn-sm btn-ghost border border-base-200 text-xs font-normal",
                    href=str(previous_url) if previous_url else "",
                ):
                    if previous_url is None:
                        attr("disabled", True)
                    text("← Prev")
                with tag.a(
                    classes="join-item btn btn-sm btn-ghost border border-base-200 text-xs font-normal",
                    href=str(next_url) if next_url else "",
                ):
                    if next_url is None:
                        attr("disabled", True)
                    text("Next →")

    @contextlib.contextmanager
    def render(self, request: Request) -> Generator[None]:
        """Render the files section."""
        page_size = sum(f.size for f in self.files if f.size)

        with tag.div(classes="flex flex-col gap-5", id="files"):
            with card(bordered=True):
                with tag.div(classes="mb-4 flex items-center justify-between gap-3"):
                    with tag.h2(classes="text-sm font-medium"):
                        text("Downloadable Files")
                    with tag.div(
                        classes="flex items-center gap-1.5 font-mono text-xs text-base-content/45"
                    ):
                        count_label = f"{self.total_count} file{'s' if self.total_count != 1 else ''}"
                        text(
                            f"{count_label} · {self.format_file_size(page_size)}"
                            if page_size > 0
                            else count_label
                        )

                if self.files:
                    with tag.div(
                        classes="overflow-x-auto rounded-xl border border-base-200/70"
                    ):
                        with tag.table(classes="table table-sm w-full"):
                            with tag.thead():
                                with tag.tr(
                                    classes="border-b border-base-200/70 text-[11px] uppercase tracking-wider text-base-content/45"
                                ):
                                    with tag.th(classes="font-medium pl-4"):
                                        text("Name")
                                    with tag.th(classes="font-medium"):
                                        text("Type")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Size")
                                    with tag.th(classes="font-medium text-right"):
                                        text("Created")
                                    with tag.th(classes="font-medium text-right pr-4"):
                                        text("")

                            with tag.tbody():
                                for file in self.files:
                                    download_url, _ = (
                                        file_service.generate_download_url(file)
                                    )
                                    with tag.tr(
                                        classes="border-b border-base-200/60 last:border-0 hover:bg-base-200/20"
                                    ):
                                        with tag.td(classes="pl-4 py-3"):
                                            with tag.div(
                                                classes="flex items-center gap-2.5"
                                            ):
                                                with tag.span(
                                                    classes="icon-file text-[14px] text-base-content/45"
                                                ):
                                                    pass
                                                with tag.span(
                                                    classes="text-xs font-medium text-base-content/90"
                                                ):
                                                    text(file.name)

                                        with tag.td():
                                            with tag.span(
                                                classes="rounded-md bg-base-200/60 px-2 py-0.5 font-mono text-[11px] text-base-content/65"
                                            ):
                                                text(file.mime_type or "unknown")

                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/70 tabular-nums"
                                        ):
                                            text(
                                                self.format_file_size(file.size)
                                                if file.size
                                                else "—"
                                            )

                                        with tag.td(
                                            classes="text-right font-mono text-xs text-base-content/50 tabular-nums"
                                        ):
                                            text(
                                                file.created_at.strftime("%Y-%m-%d")
                                                if file.created_at
                                                else "—"
                                            )

                                        with tag.td(classes="pr-4 text-right"):
                                            with tag.a(
                                                href=download_url,
                                                target="_blank",
                                                rel="noopener noreferrer",
                                                classes="inline-flex items-center gap-1 rounded-lg border border-base-200 px-2.5 py-1 text-xs text-base-content/75 transition-colors hover:bg-base-200/60 hover:text-base-content",
                                            ):
                                                with tag.span(
                                                    classes="icon-download text-[12px]"
                                                ):
                                                    pass
                                                text("Download")

                    if self.total_count > self.limit:
                        self._render_pagination(request)
                else:
                    with empty_state(
                        "No Files",
                        "This organization hasn't uploaded any downloadable files yet.",
                    ):
                        pass

            yield


__all__ = ["FilesSection"]
