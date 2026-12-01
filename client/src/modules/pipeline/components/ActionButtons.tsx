import { Button, Tooltip } from "@mui/material";
import { useId, useMemo, useState } from "react";
import type { ApplicantAction, ApplicationRow as RegistryRow } from "@/app/registry-types";
import { holdsPermission, useCurrentCompany } from "@/shared/auth";
import { SentHistoryIcon } from "@/shared/components/sent-history";

/** Registered actions this user holds the key for, in order (permission is any-of). */
export function useAllowedActions(
  actions: ApplicantAction[],
  need: "Single" | "Bulk",
): ApplicantAction[] {
  const current = useCurrentCompany();
  const held = useMemo(() => new Set(current?.permissions ?? []), [current]);
  return useMemo(
    () =>
      actions
        .filter((a) => Boolean(a[need]) && holdsPermission(held, a.permission))
        .sort((a, b) => a.order - b.order),
    [actions, held, need],
  );
}

interface Props {
  company: string;
  row: RegistryRow;
  actions: ApplicantAction[];
  /** Called after an action finished (the lists refetch through query invalidation). */
  onDone?(): void;
  canViewSentHistory: boolean;
  size?: "small" | "medium";
}

/**
 * The drawer header's action buttons. A button whose action is not eligible stays visible but
 * disabled and says why (tooltip + screen-reader text). Email-sending actions show the (i) icon.
 */
export function ActionButtons({ company, row, actions, onDone, canViewSentHistory, size }: Props) {
  const allowed = useAllowedActions(actions, "Single");
  const [open, setOpen] = useState<string | null>(null);
  const baseId = useId();
  const active = allowed.find((a) => a.id === open);

  return (
    <>
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Actions">
        {allowed.map((action) => {
          const verdict = action.eligible(row);
          const disabled = verdict !== true;
          const reasonId = `${baseId}-${action.id}`;
          return (
            <span key={action.id} className="inline-flex items-center gap-0.5">
              <Tooltip title={disabled ? verdict : ""} disableInteractive>
                <span>
                  <Button
                    size={size ?? "small"}
                    variant={action.id === "reject" ? "outlined" : "contained"}
                    color={action.id === "reject" ? "error" : "primary"}
                    disabled={disabled}
                    aria-describedby={disabled ? reasonId : undefined}
                    onClick={() => setOpen(action.id)}
                  >
                    {action.label}
                  </Button>
                </span>
              </Tooltip>
              {disabled ? (
                <span id={reasonId} className="sr-only">
                  {verdict}
                </span>
              ) : null}
              {action.sendsEmailType ? (
                <SentHistoryIcon
                  company={company}
                  applicationId={row.id}
                  emailType={action.sendsEmailType}
                  canView={canViewSentHistory}
                />
              ) : null}
            </span>
          );
        })}
      </div>
      {active?.Single ? (
        <active.Single
          company={company}
          application={row}
          onDone={() => {
            setOpen(null);
            onDone?.();
          }}
          onClose={() => setOpen(null)}
        />
      ) : null}
    </>
  );
}
