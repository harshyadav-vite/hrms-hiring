import { Button, Menu, MenuItem } from "@mui/material";
import { useId, useState } from "react";
import { Link } from "react-router";
import { Icon } from "@/shared/components/feedback/Icon";

export interface RowAction {
  /** Names the result: "Cancel interview", never a bare "Cancel". */
  label: string;
  onClick?: () => void;
  /** Navigates instead of calling `onClick`. */
  to?: string;
  /** Destructive: shown in the danger colour. */
  danger?: boolean;
  disabled?: boolean;
  /** Why it is disabled; shown to everyone, not only on hover. */
  disabledReason?: string;
}

export interface RowActionsProps {
  /** What the row is called ("REQ-0004", "Asha Rao"); added to every accessible name. */
  name: string;
  actions: RowAction[];
  /** Visible text buttons before the rest go into "More". Default 2. */
  maxVisible?: number;
}

function ActionButton({ action, name }: { action: RowAction; name: string }) {
  const reasonId = useId();
  const reason = action.disabled ? action.disabledReason : undefined;
  const common = {
    size: "small" as const,
    variant: "text" as const,
    color: action.danger ? ("error" as const) : ("primary" as const),
    "aria-label": `${action.label} ${name}`,
    disabled: action.disabled,
    "aria-describedby": reason ? reasonId : undefined,
  };
  const button =
    action.to && !action.disabled ? (
      <Button {...common} component={Link} to={action.to}>
        {action.label}
      </Button>
    ) : (
      <Button {...common} onClick={action.onClick}>
        {action.label}
      </Button>
    );
  if (!reason) return button;
  return (
    <span title={reason} className="inline-flex">
      {button}
      <span id={reasonId} className="sr-only">
        {reason}
      </span>
    </span>
  );
}

/** Up to two visible text buttons per row; anything beyond goes in a "More actions" menu. */
export function RowActions({ name, actions, maxVisible = 2 }: RowActionsProps) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const menuId = useId();
  const needsMenu = actions.length > maxVisible;
  const visible = needsMenu ? actions.slice(0, maxVisible) : actions;
  const more = needsMenu ? actions.slice(maxVisible) : [];
  if (actions.length === 0) return null;

  return (
    <span className="inline-flex flex-wrap items-center gap-0.5">
      {visible.map((a) => (
        <ActionButton key={a.label} action={a} name={name} />
      ))}
      {more.length > 0 ? (
        <>
          <Button
            size="small"
            variant="text"
            aria-label={`More actions for ${name}`}
            aria-haspopup="menu"
            aria-expanded={Boolean(anchor)}
            aria-controls={anchor ? menuId : undefined}
            endIcon={<Icon name="ChevronDown" size={14} decorative />}
            onClick={(e) => setAnchor(e.currentTarget)}
          >
            More
          </Button>
          <Menu
            id={menuId}
            open={Boolean(anchor)}
            anchorEl={anchor}
            onClose={() => setAnchor(null)}
            slotProps={{ list: { "aria-label": `More actions for ${name}` } }}
          >
            {more.map((a) => (
              <MenuItem
                key={a.label}
                dense
                disabled={a.disabled}
                {...(a.to && !a.disabled ? { component: Link, to: a.to } : {})}
                onClick={() => {
                  setAnchor(null);
                  if (!a.to) a.onClick?.();
                }}
                sx={a.danger ? { color: "var(--danger)" } : undefined}
              >
                <span className="flex flex-col">
                  <span>{a.label}</span>
                  {a.disabled && a.disabledReason ? (
                    <span className="text-xs text-ink-3">{a.disabledReason}</span>
                  ) : null}
                </span>
              </MenuItem>
            ))}
          </Menu>
        </>
      ) : null}
    </span>
  );
}
