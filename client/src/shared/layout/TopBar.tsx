import { useEffect, useState } from "react";
import { Link } from "react-router";
import { apiUrl } from "@/api/apiBase";
import { useCurrentCompany } from "@/shared/auth/permissions";
import { Icon, IconAction } from "@/shared/components/feedback/Icon";
import { useUiStore } from "@/shared/store/ui";
import { CompanySwitcher } from "./CompanySwitcher";
import { GlobalSearch } from "./GlobalSearch";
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

function CompanyMark() {
  const company = useCurrentCompany();
  const logo = apiUrl(company?.branding.logoUrl);
  const logoOk = useImageLoads(logo);
  return (
    <Link
      to="/"
      className="flex min-w-0 items-center gap-2 text-ink-1 no-underline"
      aria-label={company ? `${company.name}, home` : "Home"}
    >
      {logo && logoOk ? (
        <img src={logo} alt="" className="h-6 w-auto max-w-24 object-contain" />
      ) : (
        <span
          aria-hidden="true"
          className="flex h-7 w-7 items-center justify-center rounded-ui bg-brand text-on-brand"
        >
          <Icon name="Briefcase" decorative size={16} />
        </span>
      )}
      <span className="hidden truncate font-semibold lg:inline">
        {company?.name ?? "HRMS Hiring"}
      </span>
    </Link>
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
      <CompanyMark />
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
