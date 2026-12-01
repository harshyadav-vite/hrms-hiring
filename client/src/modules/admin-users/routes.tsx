import type { ModuleRoute } from "@/app/registry-types";

// Area "admin": /admin/users, technical admin only (`users.manage` is a global key).
export const routes: ModuleRoute[] = [
  {
    path: "users",
    area: "admin",
    permission: "users.manage",
    title: "Users",
    load: () => import("./pages/UsersPage"),
  },
];
