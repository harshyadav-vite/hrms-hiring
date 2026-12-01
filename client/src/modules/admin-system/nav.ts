import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "admin-system-health",
    label: "System health",
    to: "system-health",
    area: "admin",
    section: "Admin",
    order: 10,
    icon: "Activity",
    permission: "system.health.view",
  },
  {
    id: "admin-event-log",
    label: "Event log",
    to: "events",
    area: "admin",
    section: "Admin",
    order: 20,
    icon: "ScrollText",
    permission: "events.view",
  },
  {
    id: "admin-job-runs",
    label: "Job runs",
    to: "jobs-runs",
    area: "admin",
    section: "Admin",
    order: 30,
    icon: "Server",
    permission: "system.health.view",
  },
];
