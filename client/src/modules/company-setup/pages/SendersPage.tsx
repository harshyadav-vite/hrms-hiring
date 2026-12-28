import { Button } from "@mui/material";
import { useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import {
  useAllowedDomains,
  useSenderAction,
  type SenderAction,
  type SenderRow,
} from "@/api/hooks/companies";
import { useCompany } from "@/shared/auth";
import { ToneChip } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { Icon } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { SenderDialog } from "../components/SenderDialog";
import { SetupChecklistBanner } from "../components/SetupChecklistBanner";
import { TestChip } from "../components/TestChip";

export default function SendersPage() {
  const { slug } = useCompany();
  const confirm = useConfirm();
  const domains = useAllowedDomains(slug);
  const test = useSenderAction(slug, "test");
  const makeDefault = useSenderAction(slug, "default");
  const deactivate = useSenderAction(slug, "deactivate");
  const activate = useSenderAction(slug, "activate");
  const [dialog, setDialog] = useState<{ sender?: SenderRow } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const SENDER_ERROR: Record<SenderAction, string> = {
    test: "The test message could not be sent",
    default: "The sender could not be made the default",
    deactivate: "The sender could not be deactivated",
    activate: "The sender could not be reactivated",
  };

  const run = async (
    row: SenderRow,
    action: SenderAction,
    mutate: (id: string) => Promise<unknown>,
    done: string,
  ) => {
    setBusyId(row.id);
    try {
      await mutate(row.id);
      toast.success(done);
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "SMTP_TEST_FAILED") {
        toast.error(`Test failed: ${error.fieldErrors.sender?.join(" ") ?? error.detail}`);
      } else {
        toastApiError(e, SENDER_ERROR[action]);
      }
    } finally {
      setBusyId(null);
    }
  };

  const onDeactivate = async (row: SenderRow) => {
    const ok = await confirm({
      title: `Deactivate ${row.fromEmail}?`,
      body: row.isDefault
        ? "This is the default sender. Without a default, company set-up becomes incomplete and jobs cannot be published until you choose another."
        : "It will no longer appear in the From list.",
      confirmLabel: "Deactivate",
      tone: "danger",
    });
    if (!ok) return;
    await run(row, "deactivate", (id) => deactivate.mutateAsync({ id }), "Sender deactivated");
  };

  const columns: ColumnDef<SenderRow>[] = [
    {
      key: "fromName",
      header: "Name",
      sortable: true,
      searchable: true,
      render: (r) => (
        <span className="flex items-center gap-2">
          {r.fromName}
          {r.isDefault ? <ToneChip tone="info" label="Default" /> : null}
        </span>
      ),
    },
    { key: "fromEmail", header: "Email", sortable: true, searchable: true },
    {
      key: "status",
      header: "Status",
      filter: {
        type: "enum",
        options: [
          { value: "active", label: "Active" },
          { value: "inactive", label: "Inactive" },
        ],
      },
      render: (r) => (
        <ToneChip
          tone={r.status === "active" ? "success" : "neutral"}
          label={r.status === "active" ? "Active" : "Inactive"}
        />
      ),
    },
    {
      key: "lastTestedAt",
      header: "Last test",
      sortable: true,
      render: (r) => (
        <span className="flex flex-wrap items-center gap-2">
          <TestChip ok={r.lastTestOk} />
          {r.lastTestedAt ? (
            <span className="text-xs">{formatDateTime(r.lastTestedAt)}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      exportable: false,
      render: (r) => {
        const busy = busyId === r.id;
        const active = r.status === "active";
        return (
          <span className="flex flex-wrap gap-1">
            {active ? (
              <Button
                size="small"
                disabled={busy}
                onClick={() =>
                  void run(r, "test", (id) => test.mutateAsync({ id }), "Test message sent")
                }
                aria-label={`Send a test from ${r.fromEmail}`}
              >
                Send test
              </Button>
            ) : null}
            {active && !r.isDefault ? (
              <Button
                size="small"
                disabled={busy || r.lastTestOk !== true}
                title={r.lastTestOk === true ? undefined : "Send a test that passes first"}
                onClick={() =>
                  void run(
                    r,
                    "default",
                    (id) => makeDefault.mutateAsync({ id }),
                    "Default sender changed",
                  )
                }
                aria-label={`Make ${r.fromEmail} the default`}
              >
                Make default
              </Button>
            ) : null}
            <Button
              size="small"
              disabled={busy}
              onClick={() => setDialog({ sender: r })}
              aria-label={`Edit ${r.fromEmail}`}
            >
              Edit
            </Button>
            {active ? (
              <Button
                size="small"
                color="error"
                disabled={busy}
                onClick={() => void onDeactivate(r)}
                aria-label={`Deactivate ${r.fromEmail}`}
              >
                Deactivate
              </Button>
            ) : (
              <Button
                size="small"
                disabled={busy}
                onClick={() =>
                  void run(r, "activate", (id) => activate.mutateAsync({ id }), "Sender activated")
                }
                aria-label={`Activate ${r.fromEmail}`}
              >
                Activate
              </Button>
            )}
          </span>
        );
      },
    },
  ];

  return (
    <div className="flex flex-col gap-3">
      <PageHeader
        title="Senders"
        subtitle="The approved mailboxes this company sends from. There is no free-text From anywhere."
        actions={
          <Button
            variant="contained"
            startIcon={<Icon name="Plus" decorative />}
            onClick={() => setDialog({})}
          >
            Add sender
          </Button>
        }
      />
      <SetupChecklistBanner company={slug} />
      <DataTable<SenderRow>
        id="senders"
        endpoint="/senders"
        columns={columns}
        getRowId={(r) => r.id}
        searchPlaceholder="Search by name or email"
        defaultSort="-isDefault,fromName"
        emptyMessage={{
          noData:
            "No senders yet. Add one on an allowed domain, test it, then make it the default.",
          noMatch: "No senders match your filters",
        }}
        label="Senders"
      />
      {dialog ? (
        <SenderDialog
          company={slug}
          {...(dialog.sender ? { sender: dialog.sender } : {})}
          allowedDomains={domains.data?.domains ?? []}
          onClose={() => setDialog(null)}
        />
      ) : null}
    </div>
  );
}
