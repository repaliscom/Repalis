import contextlib
from collections.abc import Generator, Sequence

from fastapi import Request
from tagflow import tag, text

from repalis.config import settings

from ..static_urls import static_url
from ._base import base, title
from ._navigation import NavigationItem


@contextlib.contextmanager
def content(
    request: Request,
    breadcrumbs: Sequence[tuple[str, str]],
) -> Generator[None]:
    if breadcrumbs:
        with tag.div(classes="mb-5 flex items-center gap-1.5 text-xs text-base-content/50"):
            with tag.a(
                href=str(request.url_for("index")),
                classes="hover:text-base-content transition-colors",
            ):
                text("Backoffice")
            for crumb_title, href in breadcrumbs:
                with tag.span(classes="icon-chevron-right text-[12px] opacity-50"):
                    pass
                with tag.a(
                    href=href,
                    classes="hover:text-base-content transition-colors truncate max-w-[260px]",
                ):
                    text(crumb_title)
    yield


@contextlib.contextmanager
def menu(
    request: Request,
    navigation: list[NavigationItem],
    active_route_name: str,
    *,
    oob: bool = True,
) -> Generator[None]:
    menu_attrs: dict[str, str] = {}
    if oob:
        menu_attrs["hx_swap_oob"] = "true"
    with tag.ul(
        classes="menu w-full gap-0.5 p-0",
        id="menu",
        **menu_attrs,
    ):
        for item in navigation:
            with item.render(request, active_route_name):
                pass
    yield


def _is_content_swap_request(request: Request) -> bool:
    """True when the client is swapping into ``#content``.

    Boosted nav sets both ``HX-Boosted`` and ``HX-Target: content``. Either
    header is enough: proxies and caches sometimes drop one, and a full-page
    body swapped into ``#content`` nests the layout inside itself.
    """
    if request.headers.get("HX-Target") == "content":
        return True
    return bool(request.headers.get("HX-Boosted"))


@contextlib.contextmanager
def layout(
    request: Request,
    breadcrumbs: Sequence[tuple[str, str]],
    navigation: list[NavigationItem],
    active_route_name: str,
) -> Generator[None]:
    title_parts = [crumb_title for crumb_title, _ in breadcrumbs]
    if _is_content_swap_request(request):
        with content(request, breadcrumbs):
            yield
        with title(title_parts):
            pass
        with menu(request, navigation, active_route_name):
            pass
        return

    with base(request, title_parts):
        with tag.div(
            classes="drawer lg:drawer-open repalis-canvas min-h-screen lg:h-screen lg:overflow-hidden"
        ):
            with tag.input(id="menu-toggle", type="checkbox", classes="drawer-toggle"):
                pass

            # Right Content Pane (matches Seller Dashboard rounded floating shell)
            with tag.main(
                classes="drawer-content flex min-w-0 flex-1 flex-col lg:h-screen lg:overflow-hidden lg:py-2 lg:pr-2"
            ):
                # Mobile header matching DashboardLayout.tsx MobileNav
                with tag.div(
                    classes="sticky top-0 z-20 flex w-full items-center justify-between border-b border-base-200 bg-base-100 px-4 py-3 lg:hidden"
                ):
                    with tag.a(
                        href=str(request.url_for("index")),
                        classes="flex items-center gap-2",
                    ):
                        with tag.img(
                            src=static_url(request, "logo.light.svg"),
                            classes="h-6 dark:hidden",
                        ):
                            pass
                        with tag.img(
                            src=static_url(request, "logo.dark.svg"),
                            classes="h-6 hidden dark:block",
                        ):
                            pass
                        with tag.span(classes="text-xs font-medium text-base-content/50"):
                            text("Backoffice")
                    with tag.label(
                        classes="btn btn-ghost btn-sm drawer-button",
                        **{"for": "menu-toggle"},
                    ):
                        with tag.div(classes="icon-menu text-base"):
                            pass

                # Floating rounded card container matching Seller Dashboard DashboardBody
                with tag.div(
                    classes="repalis-main-shell flex flex-1 flex-col min-h-0 border-0 lg:rounded-2xl lg:border lg:overflow-y-auto px-5 py-6 md:px-8 md:py-8 min-w-0"
                ):
                    with tag.div(
                        id="content",
                        classes="w-full max-w-[1440px] mx-auto pb-8",
                        hx_boost="true",
                        hx_target="#content",
                        hx_swap="innerHTML show:no-scroll",
                    ):
                        with content(request, breadcrumbs):
                            yield

            # Left Sidebar matching Seller Dashboard DashboardSidebar.tsx
            with tag.aside(classes="drawer-side z-30"):
                with tag.label(
                    classes="drawer-overlay",
                    **{"for": "menu-toggle"},
                ):
                    pass

                with tag.div(
                    classes="repalis-sidebar h-screen sticky top-0 w-60 px-3 py-3 flex flex-col gap-2 overflow-hidden",
                    hx_boost="true",
                    hx_target="#content",
                ):
                    # Top Logo Header (pinned)
                    with tag.div(classes="flex shrink-0 items-center justify-between px-2 pt-1 pb-2"):
                        with tag.a(
                            href=str(request.url_for("index")),
                            classes="flex items-center gap-2.5",
                        ):
                            with tag.img(
                                src=static_url(request, "logo.light.svg"),
                                classes="h-6 dark:hidden",
                            ):
                                pass
                            with tag.img(
                                src=static_url(request, "logo.dark.svg"),
                                classes="h-6 hidden dark:block",
                            ):
                                pass
                        with tag.span(
                            classes="rounded-md border border-base-300 bg-base-200 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-base-content/60"
                        ):
                            text("Local · Admin" if settings.is_development() else "Admin")

                    # Scrollable Sidebar Navigation Menu
                    with tag.div(classes="min-h-0 flex-1 overflow-y-auto pr-0.5"):
                        with menu(request, navigation, active_route_name, oob=False):
                            pass

                    # Sidebar Footer (pinned, always visible)
                    with tag.div(
                        classes="shrink-0 border-t border-base-200 pt-2.5 flex flex-col gap-0.5"
                    ):
                        with tag.button(
                            type="button",
                            data_theme_toggle="true",
                            classes="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium text-base-content/60 hover:bg-base-200 hover:text-base-content transition-colors cursor-pointer",
                        ):
                            with tag.span(classes="icon-sun-moon text-sm"):
                                pass
                            with tag.span():
                                text("Toggle Theme")
                        with tag.a(
                            href=str(request.url_for("backoffice:logout")),
                            hx_boost="false",
                            classes="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium text-base-content/60 hover:bg-base-200 hover:text-base-content transition-colors",
                        ):
                            with tag.span(classes="icon-log-out text-sm"):
                                pass
                            with tag.span():
                                text("Sign out")

        with tag.script():
            text("""
                (function () {
                    function resetShellScroll(e) {
                        if (e && e.detail && e.detail.target && e.detail.target.id !== 'content') return;
                        var shell = document.querySelector('.repalis-main-shell');
                        if (shell) shell.scrollTop = 0;
                        window.scrollTo(0, 0);
                    }
                    document.addEventListener('htmx:afterSwap', resetShellScroll);
                    document.addEventListener('htmx:afterSettle', resetShellScroll);
                    document.addEventListener('htmx:pushedIntoHistory', function () {
                        requestAnimationFrame(function () { resetShellScroll(); });
                    });
                })();
            """)


__all__ = ["layout"]
