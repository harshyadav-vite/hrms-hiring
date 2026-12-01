import { Badge, Button, ButtonBase, IconButton, Popover } from "@mui/material";
import { useState } from "react";
import { useNavigate } from "react-router";
import {
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotifications,
  useUnreadCount,
  type NotificationItem,
} from "@/api/hooks/notifications";
import { toastApiError } from "@/api/errors";
import { safeNextPath } from "@/shared/auth/guards";
import { useMe } from "@/shared/auth/permissions";
import { Icon } from "@/shared/components/feedback/Icon";
import { formatDateTime } from "@/shared/utils/format";

/**
 * Bell with an unread count that polls every `/me.pollSeconds`, a list of notifications (all
 * companies, each tagged with its company when you work in more than one), mark read / mark all read,
 * and link navigation.
 */
export function NotificationBell() {
  const me = useMe();
  const navigate = useNavigate();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const open = Boolean(anchor);
  const count = useUnreadCount(me.pollSeconds);
  const list = useNotifications(open);
  const markRead = useMarkNotificationRead();
  const markAll = useMarkAllNotificationsRead();
  const unread = count.data ?? 0;
  const multiCompany = me.companies.length > 1;
  const items = list.data ?? [];

  const companyCode = (slug: string) =>
    me.companies.find((c) => c.slug === slug)?.code ?? slug.toUpperCase();

  const openItem = (n: NotificationItem) => {
    if (n.readAt === null) markRead.mutate(n.id, { onError: (e) => toastApiError(e) });
    const to = safeNextPath(n.link);
    setAnchor(null);
    if (to) navigate(to);
  };

  return (
    <>
      <IconButton
        aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
        aria-haspopup="dialog"
        aria-expanded={open ? "true" : undefined}
        onClick={(e) => setAnchor(e.currentTarget)}
      >
        <Badge
          badgeContent={unread > 0 ? unread : undefined}
          max={99}
          color="error"
          overlap="circular"
          slotProps={{ badge: { "aria-hidden": true } }}
        >
          <Icon name="Bell" decorative />
        </Badge>
      </IconButton>
      <Popover
        open={open}
        anchorEl={anchor}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: {
            role: "dialog",
            "aria-label": "Notifications",
            sx: { width: 380, maxWidth: "95vw" },
          },
        }}
      >
        <div className="flex items-center justify-between border-b border-line px-3 py-2">
          <h2 className="m-0 text-sm font-semibold">Notifications</h2>
          <Button
            size="small"
            disabled={unread === 0 || markAll.isPending}
            onClick={() => markAll.mutate(undefined, { onError: (e) => toastApiError(e) })}
          >
            Mark all as read
          </Button>
        </div>
        <div aria-busy={list.isFetching} className="max-h-96 overflow-auto">
          {list.isError ? (
            <p className="p-4 text-danger">
              Could not load notifications.{" "}
              <Button size="small" onClick={() => void list.refetch()}>
                Try again
              </Button>
            </p>
          ) : list.isLoading ? (
            <p className="p-4 text-ink-3" role="status">
              Loading notifications…
            </p>
          ) : items.length === 0 ? (
            <p className="p-4 text-ink-3">You are all caught up.</p>
          ) : (
            <ul className="m-0 list-none p-0">
              {items.map((n) => (
                <li key={n.id} className="border-b border-line last:border-b-0">
                  <ButtonBase
                    onClick={() => openItem(n)}
                    className="!block w-full !px-3 !py-2 !text-left"
                    sx={{ backgroundColor: n.readAt === null ? "var(--surface-2)" : "transparent" }}
                  >
                    <span className="flex items-start gap-2">
                      {n.readAt === null ? (
                        <span
                          className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-brand"
                          aria-hidden="true"
                        />
                      ) : (
                        <span className="w-2 shrink-0" aria-hidden="true" />
                      )}
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium text-ink-1">
                          {n.readAt === null ? <span className="sr-only">Unread: </span> : null}
                          {n.title}
                        </span>
                        {n.body ? <span className="block text-ink-3">{n.body}</span> : null}
                        <span className="mt-0.5 flex items-center gap-2 text-xs text-ink-4">
                          {multiCompany ? (
                            <span className="rounded-ui bg-surface-3 px-1.5 font-semibold text-ink-2">
                              {companyCode(n.companySlug)}
                            </span>
                          ) : null}
                          <time dateTime={n.createdAt}>{formatDateTime(n.createdAt)}</time>
                        </span>
                      </span>
                    </span>
                  </ButtonBase>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Popover>
    </>
  );
}
