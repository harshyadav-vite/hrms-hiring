import { Button, CircularProgress } from "@mui/material";
import type { ReactNode } from "react";
import { Link } from "react-router";

/** Full-area loading state. Announced to screen readers (accessibility guide, section 10). */
export function LoadingScreen({ label = "Loading…" }: { label?: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-[50vh] items-center justify-center gap-3 text-ink-3"
    >
      <CircularProgress size={20} aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

/** A centred message page: used for 403, 404 and "no company". Renders exactly one h1. */
export function MessageScreen(props: {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  /** When false the page is a fragment for use inside a layout that already has <main>. */
  standalone?: boolean;
}) {
  const body = (
    <div className="mx-auto flex max-w-lg flex-col gap-3 px-4 py-16 text-center">
      <h1 tabIndex={-1} className="text-xl font-semibold text-ink-1">
        {props.title}
      </h1>
      {props.children ? <div className="text-ink-3">{props.children}</div> : null}
      {props.actions ? (
        <div className="mt-2 flex flex-wrap justify-center gap-2">{props.actions}</div>
      ) : null}
    </div>
  );
  return props.standalone ? (
    <main id="main" tabIndex={-1}>
      {body}
    </main>
  ) : (
    body
  );
}

export function NotFoundPage({ standalone = false }: { standalone?: boolean }) {
  return (
    <MessageScreen
      standalone={standalone}
      title="Page not found"
      actions={
        <Button component={Link} to="/" variant="contained">
          Go to my start page
        </Button>
      }
    >
      The page you opened does not exist or has moved.
    </MessageScreen>
  );
}

export function ForbiddenPage({ standalone = false }: { standalone?: boolean }) {
  return (
    <MessageScreen standalone={standalone} title="You don't have permission to open this page">
      Ask your administrator if you need access. The menu only shows what your role allows.
    </MessageScreen>
  );
}
