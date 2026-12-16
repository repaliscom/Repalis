import contextlib
from collections.abc import Generator
from typing import overload

from fastapi import Request
from tagflow import attr, classes, tag, text


class NavigationItem:
    """A navigation menu item that can be a link or a collapsible group of items."""

    label: str
    route_name: str | None
    active_route_name_prefix: str | None
    icon: str | None
    section: str | None
    children: list["NavigationItem"]

    @overload
    def __init__(
        self,
        label: str,
        route_name_or_children: str,
        *,
        active_route_name_prefix: str | None = None,
        icon: str | None = None,
        section: str | None = None,
    ) -> None: ...

    @overload
    def __init__(
        self,
        label: str,
        route_name_or_children: list["NavigationItem"],
        *,
        active_route_name_prefix: str | None = None,
        icon: str | None = None,
        section: str | None = None,
    ) -> None: ...

    def __init__(
        self,
        label: str,
        route_name_or_children: str | list["NavigationItem"],
        *,
        active_route_name_prefix: str | None = None,
        icon: str | None = None,
        section: str | None = None,
    ) -> None:
        self.label = label
        if isinstance(route_name_or_children, str):
            self.route_name = route_name_or_children
            self.children = []
        else:
            self.route_name = None
            self.children = route_name_or_children
        self.active_route_name_prefix = active_route_name_prefix
        self.icon = icon
        self.section = section

    @contextlib.contextmanager
    def render(self, request: Request, active_route_name: str) -> Generator[None]:
        is_active = self._is_active(active_route_name)
        if self.section:
            with tag.li(
                classes="menu-title mt-2 first:mt-0 px-2.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-base-content/40"
            ):
                text(self.section)
        with tag.li():
            if self.route_name is not None:
                with tag.a(
                    href=str(request.url_for(self.route_name)),
                    classes="flex items-center gap-2.5",
                ):
                    if is_active:
                        classes("menu-active")
                    if self.icon:
                        with tag.span(classes=f"{self.icon} text-[15px] shrink-0"):
                            pass
                    with tag.span(classes="truncate"):
                        text(self.label)
            elif self.children:
                with tag.details():
                    if is_active:
                        attr("open", True)
                    with tag.summary(classes="flex items-center gap-2.5"):
                        if self.icon:
                            with tag.span(classes=f"{self.icon} text-[15px] shrink-0"):
                                pass
                        with tag.span(classes="truncate"):
                            text(self.label)
                    with tag.ul():
                        for child in self.children:
                            with child.render(request, active_route_name):
                                pass
        yield

    def _is_active(self, active_route_name: str) -> bool:
        if self.active_route_name_prefix is not None:
            return active_route_name.startswith(self.active_route_name_prefix)
        elif self.route_name is not None:
            return self.route_name == active_route_name
        else:
            return any(child._is_active(active_route_name) for child in self.children)


__all__ = ["NavigationItem"]
