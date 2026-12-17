import type { ModuleRoute } from "@/app/registry-types";

// Area "admin": /admin/companies, technical admin only (`companies.create` is a global key).
export const routes: ModuleRoute[] = [
  {
    path: "companies",
    area: "admin",
    permission: "companies.create",
    title: "Companies",
    load: () => import("./pages/CompaniesPage"),
  },
];
