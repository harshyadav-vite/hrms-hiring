import { Button, Dialog, DialogContent, DialogTitle, IconButton } from "@mui/material";
import { useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { unmaskCompensation } from "@/api/hooks/applications";
import { downloadCompanyDocument } from "@/api/hooks/documents";
import type { PacketPayload } from "@/api/hooks/interviews";
import { FormRenderer, type AnswerMap, type FormSchema } from "@/form-engine";
import { useConfirm } from "@/shared/components/confirm";
import { Icon } from "@/shared/components/feedback";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";

const UNMASK_MIN = 5;

/**
 * The answers by section, read-only. Compensation answers are not in the packet payload: they show
 * as "Hidden" unless the viewer holds applications.compensation.view and gives a reason through the
 * audited unmask call. Revealed values live in this component's state only.
 */
export function PacketAnswers({
  company,
  applicationId,
  number,
  answers,
}: {
  company: string;
  applicationId: string;
  number: string;
  answers: PacketPayload["form"];
}) {
  const confirm = useConfirm();
  const [revealed, setRevealed] = useState<Record<string, unknown> | null>(null);
  const [fileDoc, setFileDoc] = useState<{ id: string; name: string } | null>(null);
  const hasHidden = answers.sensitiveQuestionIds.length > 0;

  const unmask = async () => {
    const result = await confirm({
      title: "Unmask salary answers",
      body: `Salary answers for ${number} are confidential. Your reason is recorded in the audit log.`,
      confirmLabel: "Unmask",
      reason: { label: "Reason", required: true, minLength: UNMASK_MIN },
    });
    if (result === false || !result.reason) return;
    try {
      setRevealed(await unmaskCompensation(company, applicationId, result.reason));
      toast.success("Salary answers shown. They are hidden again when you leave this screen.");
    } catch (e) {
      toastApiError(e, "The salary answers could not be unmasked.");
    }
  };

  const value = { ...answers.answers, ...(revealed ?? {}) } as AnswerMap;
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
          ) : answers.canUnmask ? (
            <Button size="small" variant="outlined" onClick={() => void unmask()}>
              Unmask salary answers
            </Button>
          ) : (
            <span className="text-ink-3">Your role cannot unmask them.</span>
          )}
        </div>
      ) : null}
      <FormRenderer
        schema={answers.schema as unknown as FormSchema}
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
