import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  { path: "/login", area: "auth", title: "Sign in", load: () => import("./pages/LoginPage") },
  {
    path: "/change-password",
    area: "auth",
    title: "Change password",
    load: () => import("./pages/ChangePasswordPage"),
  },
  {
    path: "/forgot-password",
    area: "auth",
    title: "Forgot password",
    load: () => import("./pages/ForgotPasswordPage"),
  },
  {
    path: "/reset-password/:token",
    area: "auth",
    title: "Reset password",
    load: () => import("./pages/ResetPasswordPage"),
  },
];
