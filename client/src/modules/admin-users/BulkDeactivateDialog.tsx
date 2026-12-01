import { useEffect, useRef } from "react";
import { api, newIdempotencyKey } from "@/api/client";
import { toastApiError } from "@/api/errors";
import type { UserRow } from "@/api/hooks/users";
import { selectionBody, selectionCount } from "@/shared/components/bulk";
import type { BulkResult, Selection } from "@/shared/components/bulk";
import { useConfirm } from "@/shared/components/confirm";

/**
 * The grid's bulk "Deactivate" action. It asks once, through `useConfirm`, and the answer includes a
 * required reason, which the server needs. Renders nothing itself. One key per user intent.
 */
export function BulkDeactivateDialog({
  selection,
  onDone,
  onClose,
}: {
  selection: Selection;
  rows: UserRow[];
  onDone(result: BulkResult): void;
  onClose(): void;
}) {
  const confirm = useConfirm();
  const started = useRef(false);
  const key = useRef(newIdempotencyKey());

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const count = selectionCount(selection);
    void (async () => {
      const answer = await confirm({
        title: `Deactivate ${count} ${count === 1 ? "user" : "users"}?`,
        body: "They are signed out at once and cannot sign in. Their company access stays on record. You can reactivate them later.",
        confirmLabel: "Deactivate",
        tone: "danger",
        reason: { label: "Reason", required: true, minLength: 3 },
      });
      if (!answer) {
        onClose();
        return;
      }
      try {
        const res = await api.post<BulkResult>(
          "/users/bulk/deactivate",
          { ...selectionBody(selection), reason: answer.reason ?? "" },
          { idempotencyKey: key.current },
        );
        onDone(res.data);
      } catch (e) {
        toastApiError(e, "Could not deactivate the selected users");
        onClose();
      }
    })();
  }, [confirm, onClose, onDone, selection]);

  return null;
}
