import { Alert } from "@mui/material";
import { Link } from "react-router";
import { useSetupStatus } from "@/api/hooks/companies";
import { usePermission } from "@/shared/auth";

const STEPS = {
  SMTP: { label: "Mail server settings and Test", to: "settings/smtp" },
  DOMAINS: { label: "Allowed email domains", to: "settings/company" },
  SENDER: { label: "A tested default sender", to: "settings/senders" },
} as const;

/**
 * "Finish company set-up" banner for other screens (jobs, send dialogs). Renders nothing while the
 * status loads or once set-up is complete. The technical admin gets links to each step; everyone
 * else is told whom to ask.
 */
export function SetupChecklistBanner({ company }: { company: string }) {
  const status = useSetupStatus(company);
  const canManageSenders = usePermission("senders.manage");
  const canManageCompany = usePermission("companies.manage");
  const canFix = canManageSenders && canManageCompany;
  if (!status.data || status.data.complete) return null;
  return (
    <Alert severity="warning" role="status" className="mb-3">
      <strong>Company set-up is not finished.</strong> Jobs cannot be published and emails cannot be
      sent until these are done:
      <ul className="m-0 mt-1 pl-5">
        {status.data.missing.map((code) => (
          <li key={code}>
            {canFix ? (
              <Link to={`/c/${company}/${STEPS[code].to}`} className="text-brand-text">
                {STEPS[code].label}
              </Link>
            ) : (
              STEPS[code].label
            )}
          </li>
        ))}
      </ul>
      {canFix ? null : (
        <p className="m-0 mt-1">Ask the technical administrator to complete them.</p>
      )}
    </Alert>
  );
}
