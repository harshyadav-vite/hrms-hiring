import { useSearchParams } from "react-router";
import type { MessageRow } from "@/api/hooks/messages";
import { usePermission, useCompany } from "@/shared/auth";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { MessageDialog, StateChip } from "../components/MessageDialog";

const TYPE_OPTIONS = [
  ["otp_code", "Verification code"],
  ["application_received", "Application received"],
  ["interview_invitation", "Interview invitation"],
  ["interview_changed", "Interview changed"],
  ["interview_reminder", "Interview reminder"],
  ["documents_requested", "Documents requested"],
  ["documents_reupload", "Documents: please re-upload"],
  ["documents_reminder", "Documents reminder"],
  ["offer_letter", "Offer letter"],
  ["rejection", "Rejection"],
  ["staff_password_reset", "Password reset (staff)"],
  ["staff_new_device", "New sign-in (staff)"],
  ["staff_notification", "Notification (staff)"],
].map(([value, label]) => ({ value: value as string, label: label as string }));

const STATE_OPTIONS = [
  { value: "queued", label: "Queued" },
  { value: "sending", label: "Sending" },
  { value: "sent", label: "Sent" },
  { value: "failed", label: "Failed" },
  { value: "channel_off", label: "Channel off" },
];

/** `/c/<co>/settings/send-log` (`?message=<id>` opens one message: the (i) "View message" link). */
export default function SendLogPage() {
  const { slug } = useCompany();
  const canResend = usePermission("messages.resend");
  const [params, setParams] = useSearchParams();
  const messageId = params.get("message");

  const open = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set("message", id);
        else next.delete("message");
        return next;
      },
      { replace: true },
    );

  const columns: ColumnDef<MessageRow>[] = [
    {
      key: "queuedAt",
      header: "Date",
      sortable: true,
      filter: { type: "dateRange" },
      render: (r) => formatDateTime(r.sentAt ?? r.queuedAt),
    },
    {
      key: "emailType",
      header: "Type",
      sortable: true,
      filter: { type: "enum", options: TYPE_OPTIONS },
      render: (r) => r.typeLabel,
    },
    {
      key: "to",
      header: "Recipient",
      exportable: false,
      render: (r) => (r.to[0] ?? "—") + (r.to.length > 1 ? ` +${String(r.to.length - 1)}` : ""),
    },
    { key: "subject", header: "Subject", searchable: true },
    { key: "fromEmail", header: "Sender", searchable: true },
    { key: "triggeredBy", header: "Triggered by" },
    {
      key: "state",
      header: "Status",
      sortable: true,
      filter: { type: "enum", options: STATE_OPTIONS },
      render: (r) => <StateChip value={r.state} />,
    },
    { key: "attempts", header: "Attempts", sortable: true, align: "right" },
    {
      key: "channel",
      header: "Channel",
      filter: {
        type: "enum",
        options: [
          { value: "email", label: "Email" },
          { value: "whatsapp", label: "WhatsApp" },
        ],
      },
      render: (r) => (r.channel === "whatsapp" ? "WhatsApp" : "Email"),
    },
  ];

  return (
    <div className="flex flex-col gap-3">
      <PageHeader
        title="Sent messages"
        subtitle="Every email and WhatsApp message this company sent or tried to send. Codes and password links are hidden."
      />
      <DataTable<MessageRow>
        id="send-log"
        endpoint="/outbound-messages"
        columns={columns}
        getRowId={(r) => r.id}
        label="Sent messages"
        searchPlaceholder="Search by subject or sender"
        defaultSort="-queuedAt"
        emptyMessage={{
          noData: "No emails have been sent yet",
          noMatch: "No emails match your filters",
        }}
        onRowOpen={(r) => open(r.id)}
        exportScreen="Sent messages"
      />
      {messageId ? (
        <MessageDialog
          key={messageId}
          company={slug}
          messageId={messageId}
          canResend={canResend}
          onClose={() => open(null)}
          onResent={(id) => open(id)}
        />
      ) : null}
    </div>
  );
}
