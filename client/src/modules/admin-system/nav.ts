import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "admin-system-health",
    label: "System health",
    to: "system-health",
    area: "admin",
    section: "Administration",
    order: 30,
    icon: "Activity",
    permission: "system.health.view",
  },
  {
    id: "admin-event-log",
    label: "Activity log",
    to: "events",
    area: "admin",
    section: "Administration",
    order: 50,
    icon: "ScrollText",
    permission: "events.view",
  },
  {
    id: "admin-job-runs",
    label: "Background jobs",
    to: "jobs-runs",
    area: "admin",
    section: "Administration",
    order: 40,
    icon: "Server",
    permission: "system.health.view",
  },
];
