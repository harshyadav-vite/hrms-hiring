import { Button } from "@mui/material";
import { useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  unmaskCompensation,
  useApplicationAnswers,
  type ApplicationDetail,
} from "@/api/hooks/applications";
import { FormRenderer, type AnswerMap, type FormSchema } from "@/form-engine";
import { useConfirm } from "@/shared/components/confirm";
import { Icon } from "@/shared/components/feedback";
import { downloadCompanyDocument } from "@/api/hooks/documents";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";
import { Dialog, DialogContent, DialogTitle, IconButton } from "@mui/material";
import { UNMASK_MIN } from "../schemas";

/**
 * The submitted form, read-only. Compensation answers are not in the payload at all: they show as
 * "Hidden" until an HR admin gives a reason (C12); the server logs the reason, and the values live
 * in this component's state only (gone on tab change or reload).
 */
export function AnswersTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const confirm = useConfirm();
  const answers = useApplicationAnswers(company, application.id);
  const [revealed, setRevealed] = useState<Record<string, unknown> | null>(null);
  const [fileDoc, setFileDoc] = useState<{ id: string; name: string } | null>(null);

  if (answers.isLoading) return <p className="text-sm text-ink-3">Loading answers…</p>;
  if (answers.isError || !answers.data) return <p role="alert">The answers could not be loaded.</p>;
  const data = answers.data;

  const unmask = async () => {
    const result = await confirm({
      title: "Unmask salary answers",
      body: `Salary answers for ${application.number} are confidential. Your reason is recorded in the audit log.`,
      confirmLabel: "Unmask",
      reason: { label: "Reason", required: true, minLength: UNMASK_MIN },
    });
    if (result === false || !result.reason) return;
    try {
      setRevealed(await unmaskCompensation(company, application.id, result.reason));
      toast.success("Salary answers shown. They are hidden again when you leave this tab.");
    } catch (e) {
      toastApiError(e, "The salary answers could not be unmasked.");
    }
  };

  const value = { ...data.answers, ...(revealed ?? {}) } as AnswerMap;
  const hasHidden = data.sensitiveQuestionIds.length > 0;

  return (
    <div className="flex flex-col gap-3">
      {hasHidden ? (
        <div className="flex flex-wrap items-center gap-2 rounded border border-line p-2 text-sm">
          <Icon name={revealed ? "Eye" : "EyeOff"} size={14} decorative />
          <span>
            {revealed
              ? "Salary answers are visible. This access was logged."
              : "Salary answers are hidden."}
          </span>
          {revealed ? (
            <Button size="small" variant="text" onClick={() => setRevealed(null)}>
              Hide again
            </Button>
          ) : data.canUnmask ? (
            <Button size="small" variant="outlined" onClick={() => void unmask()}>
              Unmask salary answers
            </Button>
          ) : (
            <span className="text-ink-3">Your role cannot unmask them.</span>
          )}
        </div>
      ) : null}
      <FormRenderer
        schema={data.schema as unknown as FormSchema}
        mode="readonly"
        value={value}
        hideSensitive={revealed === null}
        fileViewer={(ref) =>
          ref.documentId && setFileDoc({ id: ref.documentId, name: ref.filename })
        }
      />
      {fileDoc ? (
        <Dialog
          open
          fullWidth
          maxWidth="lg"
          onClose={() => setFileDoc(null)}
          aria-label={fileDoc.name}
        >
          <DialogTitle className="flex items-center justify-between">
            {fileDoc.name}
            <IconButton aria-label="Close file" onClick={() => setFileDoc(null)}>
              <Icon name="X" size={16} decorative />
            </IconButton>
          </DialogTitle>
          <DialogContent>
            <div className="h-[70vh]">
              <DocumentViewer
                source={companyDocumentSource(company, fileDoc.id)}
                title={fileDoc.name}
                download={() => downloadCompanyDocument(company, fileDoc.id)}
              />
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}
