import { Button, Divider, Menu, MenuItem } from "@mui/material";
import { lazy, Suspense, useId, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useRegistry } from "@/app/RegistryContext";
import { useMe, useCurrentCompany } from "@/shared/auth/permissions";
import { Icon } from "@/shared/components/feedback/Icon";
import { switchCompanyPath } from "./navModel";

const NewCompanyWizard = lazy(() => import("@/modules/admin-companies/wizard/NewCompanyWizard"));

/**
 * Lists only the companies assigned to the user; renders nothing when there is just one (plan, Company
 * access per employee). Switching keeps the section you are in when the other company has it.
 * A technical administrator always gets it, even with one company, because the menu ends with
 * "New company…" (opens the wizard over the current page).
 */
export function CompanySwitcher() {
  const me = useMe();
  const current = useCurrentCompany();
  const navigate = useNavigate();
  const registry = useRegistry();
  const { pathname } = useLocation();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const menuId = useId();
  const [wizardOpen, setWizardOpen] = useState(false);
  const canCreate = me.user.isTechnicalAdmin;

  if (!canCreate && (me.companies.length < 2 || !current)) return null;

  const choose = (slug: string) => {
    setAnchor(null);
    if (slug === current?.slug) return;
    const target = me.companies.find((c) => c.slug === slug);
    navigate(
      switchCompanyPath({
        pathname,
        newSlug: slug,
        routes: registry.routes,
        newCompanyPermissions: new Set(target?.permissions ?? []),
      }),
    );
  };

  return (
    <>
      <Button
        variant="outlined"
        color="primary"
        aria-haspopup="menu"
        aria-expanded={anchor ? "true" : undefined}
        aria-controls={anchor ? menuId : undefined}
        onClick={(e) => setAnchor(e.currentTarget)}
        endIcon={<Icon name="ChevronsUpDown" decorative size={14} />}
        sx={{ whiteSpace: "nowrap" }}
      >
        <span className="sr-only">Company: </span>
        {current?.code ?? "Companies"}
      </Button>
      <Menu id={menuId} anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}>
        {me.companies.map((c) => (
          <MenuItem key={c.slug} selected={c.slug === current?.slug} onClick={() => choose(c.slug)}>
            <span className="font-semibold">{c.code}</span>
            <span className="ml-2 text-ink-3">{c.name}</span>
            {c.slug === current?.slug ? <span className="sr-only"> (current)</span> : null}
          </MenuItem>
        ))}
        {canCreate ? <Divider component="li" /> : null}
        {canCreate ? (
          <MenuItem
            onClick={() => {
              setAnchor(null);
              setWizardOpen(true);
            }}
          >
            <Icon name="Plus" decorative size={14} />
            <span className="ml-2">New company…</span>
          </MenuItem>
        ) : null}
      </Menu>
      {wizardOpen ? (
        <Suspense fallback={null}>
          <NewCompanyWizard open onClose={() => setWizardOpen(false)} />
        </Suspense>
      ) : null}
    </>
  );
}
