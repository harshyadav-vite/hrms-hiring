import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "home",
    label: "Home",
    to: "",
    area: "company",
    section: "Main",
    order: 0,
    icon: "LayoutDashboard",
    // Anyone with hiring or interview work; others land on their first screen as before (AS-26).
    permission: ["interviews.view", "applications.read", "requisitions.view", "jobs.view"],
  },
];
