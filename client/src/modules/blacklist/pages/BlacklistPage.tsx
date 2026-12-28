import { Button, Tooltip } from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  BLACKLIST_ENDPOINT,
  blacklistKeys,
  useBlacklistEntry,
  useRemoveBlacklistEntry,
  type BlacklistAdded,
  type BlacklistEntry,
} from "@/api/hooks/blacklist";
import { useCurrentCompany, useMe, usePermission } from "@/shared/auth";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { Icon, NotFoundPage } from "@/shared/components/feedback";
import { ImportButton, TemplateDownloadLink } from "@/shared/components/import";
import { PageHeader } from "@/shared/components/PageHeader";
import { EMPTY, formatDateTime } from "@/shared/utils/format";
import { REASON_OPTIONS, ReasonChip, StatusChip } from "../chips";
import { clearKnownBlocked } from "../blockedCache";
import { AddDialog } from "../components/AddDialog";
import { BulkRemoveDialog } from "../components/BulkRemoveDialog";
import { EntryDialog } from "../components/EntryDialog";
import { REASON_TEXT_MAX, REASON_TEXT_MIN } from "../schemas";

function masked(value: string) {
  return value ? (
    <span className="font-mono">{value}</span>
  ) : (
    <span className="text-ink-3">{EMPTY}</span>
  );
}

/** Route `blacklist`: every entry (blocks apply to all companies), add, remove, import, export. */
export default function BlacklistPage() {
  const company = useCurrentCompany()?.slug;
  const me = useMe();
  const canManage = usePermission("blacklist.manage");
  const confirm = useConfirm();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const [viewing, setViewing] = useState<{ entry: BlacklistEntry; justAdded: boolean } | null>(
    null,
  );
  const remove = useRemoveBlacklistEntry(company ?? "");

  const linkedId = params.get("entry");
  const linked = useBlacklistEntry(company ?? "", linkedId);

  const refresh = useCallback(() => {
    clearKnownBlocked();
    void qc.invalidateQueries({ queryKey: blacklistKeys.all(company ?? "") });
  }, [qc, company]);

  const closeEntry = useCallback(() => {
    setViewing(null);
    if (params.has("entry")) {
      const next = new URLSearchParams(params);
      next.delete("entry");
      setParams(next, { replace: true });
    }
  }, [params, setParams]);

  const removeOne = useCallback(
    async (entry: BlacklistEntry) => {
      const label = [entry.emailMasked, entry.phoneMasked].filter(Boolean).join(" and ");
      const answer = await confirm({
        title: "Remove from the blacklist",
        body: `${label} can apply again. The entry stays in the history with your reason.`,
        confirmLabel: "Remove",
        tone: "danger",
        reason: { label: "Reason for removal", required: true, minLength: REASON_TEXT_MIN },
      });
      if (!answer) return;
      const reason = (answer.reason ?? "").trim().slice(0, REASON_TEXT_MAX);
      try {
        await remove.mutateAsync({ id: entry.id, reason });
        clearKnownBlocked();
        toast.success("Removed from the blacklist");
      } catch (e) {
        toastApiError(e, "The entry could not be removed");
      }
    },
    [confirm, remove],
  );

  const columns = useMemo<ColumnDef<BlacklistEntry>[]>(
    () => [
      {
        key: "emailMasked",
        header: "Email",
        sortable: true,
        searchable: true,
        render: (r) => masked(r.emailMasked),
      },
      {
        key: "phoneMasked",
        header: "Phone",
        sortable: true,
        searchable: true,
        render: (r) => masked(r.phoneMasked),
      },
      {
        key: "reason",
        header: "Reason",
        sortable: true,
        width: 190,
        filter: { type: "enum", options: REASON_OPTIONS },
        render: (r) => <ReasonChip value={r.reason} />,
      },
      {
        key: "note",
        header: "Note",
        searchable: true,
        render: (r) => <span className="line-clamp-2">{r.note}</span>,
      },
      {
        key: "active",
        header: "Status",
        width: 130,
        filter: { type: "boolean", trueLabel: "Blocked", falseLabel: "Removed" },
        render: (r) => (
          <Tooltip
            title={r.active ? "" : `Removed: ${r.removeReason}`}
            disableInteractive
            placement="top-start"
          >
            <span tabIndex={r.active ? undefined : 0} className="inline-flex">
              <StatusChip value={r.active ? "active" : "removed"} />
            </span>
          </Tooltip>
        ),
      },
      {
        key: "addedAt",
        header: "Added",
        sortable: true,
        width: 170,
        filter: { type: "dateRange" },
        render: (r) => formatDateTime(r.addedAt),
      },
      {
        key: "addedInCompany",
        header: "Added in",
        width: 170,
        filter: {
          type: "enum",
          options: me.companies.map((c) => ({ value: c.slug, label: c.name })),
        },
        render: (r) => r.addedInCompany.name,
      },
      {
        key: "addedBy",
        header: "Added by",
        hiddenByDefault: true,
        render: (r) => r.addedBy?.name ?? "—",
      },
      {
        key: "removedAt",
        header: "Removed",
        sortable: true,
        width: 170,
        hiddenByDefault: true,
        render: (r) => (r.removedAt ? formatDateTime(r.removedAt) : "—"),
      },
      {
        key: "actions",
        header: "Actions",
        width: 110,
        exportable: false,
        render: (r) =>
          r.active ? (
            <Button
              size="small"
              variant="text"
              color="error"
              onClick={() => void removeOne(r)}
              aria-label={`Remove ${r.emailMasked || r.phoneMasked} from the blacklist`}
            >
              Remove
            </Button>
          ) : null,
      },
    ],
    [me.companies, removeOne],
  );

  const bulkActions = useMemo<BulkAction<BlacklistEntry>[]>(() => {
    if (!canManage || !company) return [];
    return [
      {
        id: "remove",
        label: "Remove…",
        permission: "blacklist.manage",
        confirm: (n) => `Remove ${n} ${n === 1 ? "entry" : "entries"} from the blacklist?`,
        disabledReason: (rows) =>
          rows.length > 0 && rows.every((r) => !r.active)
            ? "These entries are already removed"
            : null,
        Dialog: (props) => <BulkRemoveDialog company={company} {...props} />,
      },
    ];
  }, [canManage, company]);

  if (!company) return <NotFoundPage />;

  const onAdded = (added: BlacklistAdded) => {
    setAdding(false);
    toast.success("Added to the blacklist");
    setViewing({ entry: added, justAdded: true });
  };
  const shown = viewing ?? (linked.data ? { entry: linked.data, justAdded: false } : null);

  return (
    <>
      <PageHeader
        title="Blacklist"
        subtitle="Block an email or phone number from applying to any company. Nothing is rejected automatically."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <TemplateDownloadLink entity="blacklist" />
            <ImportButton entity="blacklist" title="Import blacklist" onCommitted={refresh} />
            <Button
              variant="contained"
              startIcon={<Icon name="Plus" size={15} decorative />}
              onClick={() => setAdding(true)}
            >
              Add to blacklist
            </Button>
          </div>
        }
      />
      <DataTable<BlacklistEntry>
        id="blacklist"
        label="Blacklist"
        endpoint={BLACKLIST_ENDPOINT}
        columns={columns}
        getRowId={(r) => r.id}
        getRowLabel={(r) => `Select entry ${r.emailMasked || r.phoneMasked}`}
        searchPlaceholder="Search by email or phone as shown, or the note"
        defaultSort="-addedAt"
        density="compact"
        exportScreen="Blacklist"
        selectable
        bulkActions={bulkActions}
        onRowOpen={(r) => setViewing({ entry: r, justAdded: false })}
        emptyMessage={{
          noData: "Nobody is blacklisted yet.",
          noMatch: "No entries match your filters",
          ...(canManage
            ? {
                hint: "Block an email or phone so it cannot apply again.",
                action: { label: "Add to blacklist", onClick: () => setAdding(true) },
              }
            : { hint: "Blocked emails and phones appear here." }),
        }}
      />
      {adding ? (
        <AddDialog company={company} onAdded={onAdded} onClose={() => setAdding(false)} />
      ) : null}
      {shown ? (
        <EntryDialog
          company={company}
          entry={shown.entry}
          justAdded={shown.justAdded}
          onClose={closeEntry}
        />
      ) : null}
    </>
  );
}
