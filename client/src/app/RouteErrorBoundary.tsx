import { Button } from "@mui/material";
import { isRouteErrorResponse, useRouteError } from "react-router";
import { isApiError } from "@/api/errors";
import { MessageScreen } from "@/shared/components/feedback/Screens";

/** Describe whatever a route threw in words a user can act on. */
export function describeRouteError(error: unknown): {
  title: string;
  body: string;
  status?: number;
} {
  if (isRouteErrorResponse(error)) {
    if (error.status === 404)
      return { title: "Page not found", body: "The page you opened does not exist.", status: 404 };
    return {
      title: "This page could not be shown",
      body: error.statusText || "Something went wrong.",
      status: error.status,
    };
  }
  if (isApiError(error)) {
    return {
      title: error.title || "Something went wrong",
      body:
        error.detail ||
        "Please try again. If it keeps happening, tell support the reference below.",
      status: error.status,
    };
  }
  const name = error instanceof Error ? error.name : "";
  const message = error instanceof Error ? error.message : "";
  if (
    name === "ChunkLoadError" ||
    /dynamically imported module|Importing a module script failed/i.test(message)
  ) {
    return {
      title: "A new version is available",
      body: "The app was updated while this page was open. Reload to continue; nothing you saved is lost.",
    };
  }
  return {
    title: "Something went wrong",
    body: "This page hit an unexpected problem. Reloading usually fixes it.",
  };
}

/** `errorElement` for routes: keeps the layout, says what happened, offers reload and a way home. */
export function RouteErrorBoundary({ standalone = false }: { standalone?: boolean }) {
  const error = useRouteError();
  const info = describeRouteError(error);
  if (import.meta.env.DEV) console.error(error);
  const trace = isApiError(error) && error.traceId ? error.traceId.slice(0, 8) : null;
  return (
    <MessageScreen
      standalone={standalone}
      title={info.title}
      actions={
        <>
          <Button variant="contained" onClick={() => window.location.reload()}>
            Reload page
          </Button>
          <Button variant="outlined" onClick={() => window.location.assign("/")}>
            Go to start page
          </Button>
        </>
      }
    >
      <p className="m-0">{info.body}</p>
      {trace ? <p className="mt-2 text-xs">Reference: {trace}</p> : null}
    </MessageScreen>
  );
}
