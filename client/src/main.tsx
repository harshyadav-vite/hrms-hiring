import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "@/app/App";
import "@/styles/fonts";
import "@/styles/globals.css";

const container = document.getElementById("root");
if (!container) throw new Error("#root not found");

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Development only: log accessibility violations to the console as they are introduced.
if (import.meta.env.DEV) {
  void Promise.all([import("react"), import("react-dom"), import("@axe-core/react")])
    .then(([React, ReactDOM, axe]) => axe.default(React, ReactDOM, 1000))
    .catch(() => undefined);
}
