import contextlib
from collections.abc import Generator, Sequence

from fastapi import Request
from tagflow import tag, text

from repalis.config import settings

from ..static_urls import static_url


def _environment_banner() -> None:
    if not settings.is_sandbox():
        return
    with tag.div(
        classes="w-full flex items-center justify-center py-1 px-3 border-b border-base-200 repalis-canvas"
    ):
        with tag.span(
            classes="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 text-amber-400 px-2.5 py-0.5 text-[10px] font-medium uppercase tracking-widest"
        ):
            text("SANDBOX ENVIRONMENT")


@contextlib.contextmanager
def title(title_parts: Sequence[str]) -> Generator[None]:
    with tag.title(id="page_title", hx_swap_oob="true"):
        text(
            " · ".join((*title_parts, "Repalis Backoffice")),
        )
    yield


@contextlib.contextmanager
def base(request: Request, title_parts: Sequence[str]) -> Generator[None]:
    with tag.html(lang="en", data_theme="repalis-dark", classes="dark antialiased"):
        with tag.head():
            with tag.meta(charset="utf-8"):
                pass
            with tag.meta(
                name="viewport", content="width=device-width, initial-scale=1.0"
            ):
                pass
            with tag.link(
                href=static_url(request, "favicon-backoffice.png"),
                rel="icon",
                type="image/png",
            ):
                pass
            with tag.link(
                href=static_url(request, "styles.css"),
                rel="stylesheet",
                type="text/css",
            ):
                pass
            with tag.script(src=static_url(request, "scripts.js")):
                pass
            with title(title_parts):
                pass

            with tag.script(type="text/hyperscript"):
                text("""
                on every htmx:beforeSend from <form />
                    for submitButton in <button[type='submit'] /> in it
                    toggle @disabled on submitButton until htmx:afterOnLoad
                    end
                end

                behavior CopyToClipboard
                    on click call navigator.clipboard.writeText(@data-clipboard-text)
                    then add @disabled to me
                    then toggle .hidden on <div /> in me
                    then wait 5s
                    then toggle .hidden on <div /> in me
                    then remove @disabled from me
                end
                """)

        with tag.body(classes="repalis-canvas min-h-screen antialiased"):
            _environment_banner()
            yield

            with tag.div(id="modal"):
                pass

            with tag.div(
                classes="fixed z-40 bottom-3 right-3 hidden rounded-full bg-base-200 border border-base-300 p-2 shadow-md",
                _="""
                on htmx:beforeSend from document
                  remove .hidden
                end
                on htmx:historyRestore from document
                  add .hidden
                end
                on htmx:afterOnLoad from document
                  add .hidden
                end
              """,
            ):
                with tag.span(classes="loading loading-spinner loading-sm"):
                    pass


__all__ = ["base", "title"]
