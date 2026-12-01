import type { ModuleRoute } from "@/app/registry-types";

// Area "staff": signed in, inside AppLayout, no company in the URL. Reached from the user menu.
export const routes: ModuleRoute[] = [
  {
    path: "/account",
    area: "staff",
    title: "My account",
    load: () => import("./pages/AccountPage"),
  },
];
