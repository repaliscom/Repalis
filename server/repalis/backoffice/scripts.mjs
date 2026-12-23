import htmx from "htmx.org";
import "hyperscript.org";
import { EventSourcePlus } from "event-source-plus";

window.htmx = htmx;

// Full HTML swapped into #content nests the sidebar inside itself.
const extractContentSwapPartial = (html) => {
  if (!/<html[\s>]/i.test(html)) {
    return null;
  }
  const doc = new DOMParser().parseFromString(html, "text/html");
  const content = doc.getElementById("content");
  if (!content) {
    return null;
  }
  const pieces = [content.innerHTML];
  for (const el of doc.querySelectorAll("[hx-swap-oob], [data-hx-swap-oob]")) {
    if (content.contains(el)) {
      continue;
    }
    pieces.push(el.outerHTML);
  }
  return pieces.join("");
};

document.addEventListener("htmx:beforeSwap", (event) => {
  const { target, serverResponse } = event.detail;
  if (!target || target.id !== "content" || typeof serverResponse !== "string") {
    return;
  }
  const partial = extractContentSwapPartial(serverResponse);
  if (partial !== null) {
    event.detail.serverResponse = partial;
  }
});

let pendingContentRequest = null;

// Latest navigation wins, like a full page load. Completion is tracked on the
// XHR because htmx:afterRequest doesn't bubble once a swap detaches the link.
// Uses htmx's request class so history snapshots don't keep the loading state.
document.addEventListener("htmx:beforeSend", (event) => {
  const { target, elt, xhr } = event.detail;
  if (!target || target.id !== "content") {
    return;
  }
  pendingContentRequest?.abort();
  pendingContentRequest = xhr;
  target.classList.add(htmx.config.requestClass);
  xhr.addEventListener("loadend", () => {
    if (pendingContentRequest === xhr) {
      pendingContentRequest = null;
      target.classList.remove(htmx.config.requestClass);
    }
  });
  if (elt.closest(".drawer-side")) {
    document.getElementById("menu-toggle").checked = false;
  }
});

const formPostSSE = (formElement, target) => {
  const eventSource = new EventSourcePlus(formElement.action, {
    method: formElement.method || "GET",
    body: new FormData(formElement),
    withCredentials: true,
    retryStrategy: "on-error",
  });
  const controller = eventSource.listen({
    onRequest() {
      formElement
        .querySelectorAll('button[type="submit"]')
        .forEach((button) => {
          button.disabled = true;
        });
    },
    onMessage(message) {
      htmx.swap(target, message.data, { swapStyle: "innerHTML" });
      if (message.event === "close") {
        controller.abort();
        formElement
          .querySelectorAll('button[type="submit"]')
          .forEach((button) => {
            button.disabled = false;
          });
      }
    },
    onResponse({ response }) {
      if (response.status === 422) {
        controller.abort();
        return;
      }
    },
  });
};

window.formPostSSE = formPostSSE;

const THEME_STORAGE_KEY = "repalis-backoffice-theme";
const REDUCED_MOTION_QUERY = window.matchMedia(
  "(prefers-reduced-motion: reduce)",
);

const applyTheme = (theme) => {
  const resolved = theme === "repalis-light" ? "repalis-light" : "repalis-dark";
  const root = document.documentElement;
  root.setAttribute("data-theme", resolved);
  root.classList.toggle("dark", resolved === "repalis-dark");
};

applyTheme(localStorage.getItem(THEME_STORAGE_KEY) || "repalis-dark");

let activeThemeTransition = null;

const runRepalisThemeTransition = (nextTheme, originX, originY) => {
  const root = document.documentElement;
  const toLight = nextTheme === "repalis-light";

  if (
    REDUCED_MOTION_QUERY.matches ||
    typeof document.startViewTransition !== "function"
  ) {
    localStorage.setItem(THEME_STORAGE_KEY, nextTheme);
    applyTheme(nextTheme);
    return;
  }

  if (activeThemeTransition) {
    try {
      activeThemeTransition.skipTransition();
    } catch {
      // Ignore already finished transitions.
    }
  }

  const width = window.innerWidth;
  const height = window.innerHeight;
  const cx = Number.isFinite(originX) ? originX : 56;
  const cy = Number.isFinite(originY) ? originY : height - 40;
  const furthestDist = Math.hypot(
    Math.max(cx, width - cx),
    Math.max(cy, height - cy),
  );

  // Architectural 1.2:1 elliptical silk contour guaranteed to cover furthest corner at 100%.
  root.style.setProperty("--rp-ox", `${Math.round(cx)}px`);
  root.style.setProperty("--rp-oy", `${Math.round(cy)}px`);
  root.style.setProperty("--rp-rx", `${Math.ceil(furthestDist * 1.25)}px`);
  root.style.setProperty("--rp-ry", `${Math.ceil(furthestDist * 1.05)}px`);
  root.setAttribute("data-theme-transition", toLight ? "light" : "dark");

  const transition = document.startViewTransition(() => {
    localStorage.setItem(THEME_STORAGE_KEY, nextTheme);
    applyTheme(nextTheme);
  });

  activeThemeTransition = transition;

  transition.finished.finally(() => {
    if (activeThemeTransition === transition) {
      activeThemeTransition = null;
      root.removeAttribute("data-theme-transition");
    }
  });
};

document.addEventListener("click", (event) => {
  const toggleBtn = event.target.closest("[data-theme-toggle]");
  if (!toggleBtn) {
    return;
  }
  const current = document.documentElement.getAttribute("data-theme");
  const next = current === "repalis-light" ? "repalis-dark" : "repalis-light";
  const rect = toggleBtn.getBoundingClientRect();
  const originX =
    event.clientX > 0 ? event.clientX : rect.left + rect.width / 2;
  const originY =
    event.clientY > 0 ? event.clientY : rect.top + rect.height / 2;
  runRepalisThemeTransition(next, originX, originY);
});

const resetShellScroll = (event) => {
  if (event?.detail?.target && event.detail.target.id !== "content") {
    return;
  }
  const shell = document.querySelector(".repalis-main-shell");
  if (shell) {
    shell.scrollTop = 0;
  }
  window.scrollTo(0, 0);
};

document.addEventListener("htmx:afterSwap", (event) => {
  applyTheme(localStorage.getItem(THEME_STORAGE_KEY) || "repalis-dark");
  resetShellScroll(event);
});

document.addEventListener("htmx:afterSettle", (event) => {
  resetShellScroll(event);
});

document.addEventListener("htmx:pushedIntoHistory", () => {
  requestAnimationFrame(() => resetShellScroll());
});

const SIDEBAR_STORAGE_KEY = "repalis-backoffice-sidebar";
const DESKTOP_MEDIA_QUERY = window.matchMedia("(min-width: 64rem)");

const applySidebarState = (state) => {
  const collapsed = state === "collapsed";
  document.documentElement.setAttribute(
    "data-sidebar",
    collapsed ? "collapsed" : "expanded",
  );
  const sidebar = document.querySelector(".drawer-side");
  if (sidebar) {
    if (collapsed && DESKTOP_MEDIA_QUERY.matches) {
      sidebar.setAttribute("aria-hidden", "true");
    } else {
      sidebar.removeAttribute("aria-hidden");
    }
  }
};

applySidebarState(localStorage.getItem(SIDEBAR_STORAGE_KEY) || "expanded");

document.addEventListener("DOMContentLoaded", () => {
  applySidebarState(localStorage.getItem(SIDEBAR_STORAGE_KEY) || "expanded");
});

const toggleSidebar = () => {
  if (!DESKTOP_MEDIA_QUERY.matches) {
    const toggle = document.getElementById("menu-toggle");
    if (toggle) {
      toggle.checked = !toggle.checked;
    }
    return;
  }
  const current = document.documentElement.getAttribute("data-sidebar");
  const next = current === "collapsed" ? "expanded" : "collapsed";
  localStorage.setItem(SIDEBAR_STORAGE_KEY, next);
  applySidebarState(next);
};

document.addEventListener("keydown", (event) => {
  if (
    event.altKey ||
    event.shiftKey ||
    !(event.metaKey || event.ctrlKey) ||
    event.key.toLowerCase() !== "b"
  ) {
    return;
  }
  const target = event.target;
  if (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      target.tagName === "INPUT" ||
      target.tagName === "TEXTAREA" ||
      target.tagName === "SELECT")
  ) {
    return;
  }
  event.preventDefault();
  toggleSidebar();
});

DESKTOP_MEDIA_QUERY.addEventListener("change", () => {
  applySidebarState(localStorage.getItem(SIDEBAR_STORAGE_KEY) || "expanded");
});

document.addEventListener("htmx:afterSwap", () => {
  applySidebarState(localStorage.getItem(SIDEBAR_STORAGE_KEY) || "expanded");
});

document.addEventListener("htmx:historyRestore", () => {
  applySidebarState(localStorage.getItem(SIDEBAR_STORAGE_KEY) || "expanded");
});
