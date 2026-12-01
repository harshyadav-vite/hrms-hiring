import { IconButton, Tooltip } from "@mui/material";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { Icon } from "@/shared/components/feedback/Icon";

export interface Breadcrumb {
  label: string;
  /** Omit on the last (current) crumb. */
  to?: string;
}

export interface PageHeaderProps {
  title: string;
  subtitle?: string;
  /** Buttons on the right: "New X", import, export. */
  actions?: ReactNode;
  breadcrumbs?: Breadcrumb[];
  /** Link to this screen's help page (a "?" button). */
  helpTo?: string;
}

/** The top of every screen: breadcrumbs, exactly one <h1>, optional subtitle, actions. */
export function PageHeader({ title, subtitle, actions, breadcrumbs, helpTo }: PageHeaderProps) {
  return (
    <div className="mb-4 flex flex-col gap-1">
      {breadcrumbs && breadcrumbs.length > 0 ? (
        <nav aria-label="Breadcrumb">
          <ol className="m-0 flex list-none flex-wrap items-center gap-1 p-0 text-xs text-ink-3">
            {breadcrumbs.map((crumb, i) => {
              const last = i === breadcrumbs.length - 1;
              return (
                <li key={`${crumb.label}-${i}`} className="flex items-center gap-1">
                  {crumb.to && !last ? (
                    <Link to={crumb.to} className="text-brand-text">
                      {crumb.label}
                    </Link>
                  ) : (
                    <span aria-current={last ? "page" : undefined}>{crumb.label}</span>
                  )}
                  {last ? null : <Icon name="ChevronRight" decorative size={12} />}
                </li>
              );
            })}
          </ol>
        </nav>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1">
          <h1 className="m-0 truncate text-xl font-semibold text-ink-1">{title}</h1>
          {helpTo ? (
            <Tooltip title="Help for this page">
              <IconButton component={Link} to={helpTo} aria-label="Help for this page">
                <Icon name="CircleHelp" decorative size={16} />
              </IconButton>
            </Tooltip>
          ) : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      {subtitle ? <p className="m-0 text-ink-3">{subtitle}</p> : null}
    </div>
  );
}
