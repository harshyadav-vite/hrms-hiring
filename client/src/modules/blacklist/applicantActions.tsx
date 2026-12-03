import type { ApplicantAction, ApplicationRow } from "@/app/registry-types";
import { AddAction } from "./components/AddAction";
import { isKnownBlocked } from "./blockedCache";

/**
 * Drawer action "Blacklist this email/phone" (CONTRACTS 9.5, AS-188). Eligible for every application:
 * the registry's `eligible` is synchronous, so "Already blacklisted" comes from a module-level cache
 * that the dialog's server check (`GET .../blacklist?applicationId=`) and a successful add fill. Before
 * the first check the button is on and the dialog itself says so and disables Save.
 */
export const applicantActions: ApplicantAction[] = [
  {
    id: "blacklist",
    label: "Blacklist this email/phone",
    order: 90,
    permission: "blacklist.manage",
    eligible: (a: ApplicationRow) => (isKnownBlocked(a.id) ? "Already blacklisted" : true),
    Single: ({ company, application, onDone, onClose }) => (
      <AddAction company={company} application={application} onDone={onDone} onClose={onClose} />
    ),
  },
];
