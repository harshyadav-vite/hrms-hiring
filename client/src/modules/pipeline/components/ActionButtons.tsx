import { Button, Menu, MenuItem, Tooltip } from "@mui/material";
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ApplicantAction, ApplicationRow as RegistryRow } from "@/app/registry-types";
import { holdsPermission, useCurrentCompany } from "@/shared/auth";
import { Icon } from "@/shared/components/feedback";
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
  /**
   * Keep the buttons on one line: the ones that do not fit move into a "More" menu, in the same
   * order and with the same eligibility reasons (header of the applicant panel).
   */
  collapse?: boolean;
}

/**
 * The drawer header's action buttons. A button whose action is not eligible stays visible but
 * disabled and says why (tooltip + screen-reader text). Email-sending actions show the (i) icon.
 * With `collapse` the row never wraps: what does not fit goes into the "More" menu.
 */
export function ActionButtons({
  company,
  row,
  actions,
  onDone,
  canViewSentHistory,
  size,
  collapse = false,
}: Props) {
  const allowed = useAllowedActions(actions, "Single");
  const [open, setOpen] = useState<string | null>(null);
  const baseId = useId();
  const active = allowed.find((a) => a.id === open);

  // Priority+ layout: start with everything inline, and after every render drop the last inline
  // button while the row overflows. A resize of the outer box starts the fit again.
  const outerRef = useRef<HTMLDivElement>(null);
  const rowRef = useRef<HTMLDivElement>(null);
  const [inlineCount, setInlineCount] = useState(allowed.length);
  const total = allowed.length;
  const idsKey = allowed.map((a) => a.id).join("|");
  // A different set of actions starts the fit again (state adjusted during render, not in an effect).
  const [fittedFor, setFittedFor] = useState(idsKey);
  if (fittedFor !== idsKey) {
    setFittedFor(idsKey);
    setInlineCount(total);
  }
  const [fit, setFit] = useState(0);
  useEffect(() => {
    const outer = outerRef.current;
    if (!collapse || !outer || typeof ResizeObserver === "undefined") return undefined;
    // Also fires once when observation starts, which is after the first real layout.
    const observer = new ResizeObserver(() => {
      setInlineCount(total);
      setFit((n) => n + 1);
    });
    observer.observe(outer);
    return () => observer.disconnect();
  }, [collapse, total]);
  useLayoutEffect(() => {
    const el = rowRef.current;
    if (collapse && el && inlineCount > 0 && el.scrollWidth > el.clientWidth + 1) {
      setInlineCount(inlineCount - 1);
    }
  }, [collapse, inlineCount, fit]);
  const shown = collapse ? Math.min(inlineCount, total) : total;
  const inline = allowed.slice(0, shown);
  const overflow = allowed.slice(shown);

  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);

  function renderButton(action: ApplicantAction) {
    const verdict = action.eligible(row);
    const disabled = verdict !== true;
    const reasonId = `${baseId}-${action.id}`;
    return (
      <span key={action.id} className="inline-flex shrink-0 items-center gap-0.5">
        <Tooltip title={disabled ? verdict : ""} disableInteractive>
          <span>
            <Button
              size={size ?? "small"}
              variant={action.id === "reject" ? "outlined" : "contained"}
              color={action.id === "reject" ? "error" : "primary"}
              disabled={disabled}
              aria-describedby={disabled ? reasonId : undefined}
              onClick={() => setOpen(action.id)}
              sx={collapse ? { whiteSpace: "nowrap" } : undefined}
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
  }

  return (
    <>
      <div
        ref={outerRef}
        className={collapse ? "flex min-w-0 flex-1 items-center gap-1" : "contents"}
      >
        <div
          ref={rowRef}
          className={
            collapse
              ? "flex min-w-0 flex-1 items-center gap-1 overflow-hidden"
              : "flex flex-wrap items-center gap-1"
          }
          role="group"
          aria-label="Actions"
        >
          {inline.map(renderButton)}
        </div>
        {overflow.length > 0 ? (
          <>
            <Button
              size={size ?? "small"}
              variant="outlined"
              className="shrink-0"
              aria-haspopup="menu"
              aria-expanded={menuAnchor ? true : undefined}
              onClick={(e) => setMenuAnchor(e.currentTarget)}
              endIcon={<Icon name="ChevronDown" size={14} decorative />}
              sx={{ whiteSpace: "nowrap", flexShrink: 0 }}
            >
              More
            </Button>
            <Menu
              anchorEl={menuAnchor}
              open={Boolean(menuAnchor)}
              onClose={() => setMenuAnchor(null)}
              slotProps={{ list: { "aria-label": "More actions" } }}
            >
              {overflow.map((action) => {
                const verdict = action.eligible(row);
                const disabled = verdict !== true;
                return (
                  <MenuItem
                    key={action.id}
                    disabled={disabled}
                    title={disabled ? verdict : undefined}
                    onClick={() => {
                      setMenuAnchor(null);
                      setOpen(action.id);
                    }}
                  >
                    <span className="flex flex-col">
                      <span>{action.label}</span>
                      {disabled ? <span className="text-xs text-ink-3">{verdict}</span> : null}
                    </span>
                  </MenuItem>
                );
              })}
            </Menu>
          </>
        ) : null}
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
