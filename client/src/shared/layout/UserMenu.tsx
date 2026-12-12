import { Button, Divider, Menu, MenuItem } from "@mui/material";
import { useId, useState } from "react";
import { useNavigate } from "react-router";
import { endSession } from "@/api/hooks/auth";
import { useMe } from "@/shared/auth/permissions";
import { Icon } from "@/shared/components/feedback/Icon";
import { RoleChips } from "./RoleChips";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return (
    (parts[0]?.[0] ?? "") + (parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? "") : "")
  ).toUpperCase();
}

export function UserMenu() {
  const { user } = useMe();
  const navigate = useNavigate();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const menuId = useId();
  return (
    <>
      <Button
        aria-haspopup="menu"
        aria-expanded={anchor ? "true" : undefined}
        aria-controls={anchor ? menuId : undefined}
        onClick={(e) => setAnchor(e.currentTarget)}
        color="primary"
        sx={{ gap: 1, color: "var(--ink-1)" }}
      >
        <span
          aria-hidden="true"
          className="flex h-7 w-7 items-center justify-center rounded-full bg-brand text-xs font-bold text-on-brand"
        >
          {initials(user.fullName)}
        </span>
        <span className="sr-only md:not-sr-only md:max-w-40 md:truncate">{user.fullName}</span>
        <span className="sr-only"> (account menu)</span>
      </Button>
      <Menu id={menuId} anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}>
        <div className="px-4 pb-2 pt-1">
          <p className="m-0 font-semibold text-ink-1">{user.fullName}</p>
          <p className="m-0 text-xs text-ink-3">{user.email}</p>
          <p className="m-0 text-xs text-ink-3">Employee ID {user.employeeId}</p>
          <RoleChips className="mt-2" />
        </div>
        <Divider />
        <MenuItem
          onClick={() => {
            setAnchor(null);
            navigate("/account");
          }}
        >
          <Icon name="UserRound" decorative size={16} />
          <span className="ml-2">My account</span>
        </MenuItem>
        <MenuItem
          onClick={() => {
            setAnchor(null);
            endSession("signed_out");
          }}
        >
          <Icon name="LogOut" decorative size={16} />
          <span className="ml-2">Sign out</span>
        </MenuItem>
      </Menu>
    </>
  );
}
