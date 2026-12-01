import { useEffect, useRef, useState } from "react";
import { useLocation, useMatches } from "react-router";

export interface RouteHandle {
  title?: string;
}

/** Focus the page's <h1> (or <main>) so keyboard and screen-reader users start at the top. */
export function focusRouteTarget(): void {
  const main = document.getElementById("main");
  const target = main?.querySelector<HTMLElement>("h1") ?? main;
  if (!target) return;
  if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
  target.focus();
}

function focusIsLost(): boolean {
  const active = document.activeElement;
  return active === document.body || active === document.getElementById("main");
}

/**
 * Wired once per layout (accessibility guide, section 4). On every navigation it
 *  - sets the document title from the route's `handle.title`,
 *  - says the title in a polite live region,
 *  - moves focus to <main>, then to the <h1> once a lazy page has rendered it.
 * The first render announces but does not steal focus.
 */
export function RouteAnnouncer() {
  const matches = useMatches();
  const { pathname } = useLocation();
  const title =
    [...matches]
      .reverse()
      .map((m) => (m.handle as RouteHandle | undefined)?.title)
      .find((t): t is string => Boolean(t)) ?? "HRMS";
  const [message, setMessage] = useState("");
  const first = useRef(true);

  useEffect(() => {
    document.title = `${title} · HRMS`;
    setMessage(title);
    if (first.current) {
      first.current = false;
      return;
    }
    focusRouteTarget();
    // A lazy page renders its heading a moment later: move from <main> to <h1> if focus is still lost.
    const timers = [250, 800].map((ms) =>
      window.setTimeout(() => {
        if (focusIsLost() && document.getElementById("main")?.querySelector("h1"))
          focusRouteTarget();
      }, ms),
    );
    return () => timers.forEach((t) => window.clearTimeout(t));
    // The title is part of the dependency list on purpose: same path, new title is a new page.
  }, [pathname, title]);

  return (
    <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
      {message}
    </div>
  );
}

/** First focusable element of every layout. Moves focus to <main> without touching the URL hash. */
export function SkipLink() {
  return (
    <a
      className="skip-link"
      href="#main"
      onClick={(e) => {
        e.preventDefault();
        const main = document.getElementById("main");
        main?.focus();
        main?.scrollIntoView?.();
      }}
    >
      Skip to main content
    </a>
  );
}
