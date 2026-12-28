import { useEffect, useState } from "react";
import { Link } from "react-router";
import { apiUrl } from "@/api/apiBase";
import { useCurrentCompany } from "@/shared/auth/permissions";
import { IconAction } from "@/shared/components/feedback/Icon";
import { useUiStore } from "@/shared/store/ui";
import { CompanySwitcher } from "./CompanySwitcher";
import { GlobalSearch } from "./GlobalSearch";
import { HrmsMark } from "./HrmsMark";
import { NotificationBell } from "./NotificationBell";
import { UserMenu } from "./UserMenu";

/** Show the logo only if it loads (a company may not have uploaded one yet). */
function useImageLoads(src: string | undefined): boolean {
  const [loaded, setLoaded] = useState<string | null>(null);
  useEffect(() => {
    if (!src) return;
    let cancelled = false;
    const probe = new Image();
    probe.onload = () => !cancelled && setLoaded(src);
    probe.src = src;
    return () => {
      cancelled = true;
    };
  }, [src]);
  return Boolean(src) && loaded === src;
}

/** Home link with the HRMS mark, then the open company (its logo if it loads, and its name). */
function BrandArea() {
  const company = useCurrentCompany();
  const logo = apiUrl(company?.branding.logoUrl);
  const logoOk = useImageLoads(logo);
  return (
    <div className="flex min-w-0 items-center gap-3">
      <Link to="/" className="flex items-center rounded-ui no-underline">
        <HrmsMark />
        <span className="sr-only">, home</span>
      </Link>
      {company ? (
        <span className="hidden min-w-0 items-center gap-2 border-l border-line pl-3 lg:flex">
          {logo && logoOk ? (
            <img src={logo} alt="" className="h-6 w-auto max-w-24 object-contain" />
          ) : null}
          <span className="truncate font-medium text-ink-2">{company.name}</span>
        </span>
      ) : null}
    </div>
  );
}

/** The single page header landmark: menu toggle, company, switcher, search, palette, bell, user. */
export function TopBar(props: { collapsed: boolean; isPhone: boolean; onToggleMenu: () => void }) {
  const setPaletteOpen = useUiStore((s) => s.setCommandPaletteOpen);
  const menuLabel = props.isPhone ? "Open menu" : props.collapsed ? "Expand menu" : "Collapse menu";
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line bg-surface px-2">
      <IconAction
        icon={props.isPhone ? "Menu" : props.collapsed ? "PanelLeftOpen" : "PanelLeftClose"}
        label={menuLabel}
        onClick={props.onToggleMenu}
        {...(props.isPhone ? {} : { "aria-expanded": !props.collapsed })}
      />
      <BrandArea />
      <CompanySwitcher />
      <div className="mx-2 min-w-0 max-w-xl flex-1">
        <GlobalSearch />
      </div>
      <div className="ml-auto flex items-center gap-1">
        <IconAction
          icon="Command"
          label="Open command palette (Ctrl+K)"
          onClick={() => setPaletteOpen(true)}
        />
        <NotificationBell />
        <UserMenu />
      </div>
    </header>
  );
}
