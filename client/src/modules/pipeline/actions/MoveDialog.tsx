import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  FormLabel,
  Radio,
  RadioGroup,
} from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError, useIdempotentMutation } from "@/api/errors";
import {
  bulkMove,
  useMoveApplication,
  useStageOptions,
  type ApplicationRow,
  type StageOption,
} from "@/api/hooks/applications";
import { usePipelineColumns } from "@/api/hooks/stages";
import { selectionBody, type BulkResult, type Selection } from "@/shared/components/bulk";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

/** Applied, Screening, Shortlisted and active custom sub-stages: the only manual targets (H02). */
export function useMovableStages(company: string) {
  const all = useStageOptions(company);
  return {
    ...all,
    data: all.data?.filter(
      (s) =>
        ["applied", "screening", "shortlisted"].includes(s.value) || s.value.startsWith("custom:"),
    ),
  };
}

/** The manual targets for one application: core stages plus the custom columns of its job's pipeline. */
export function movableForJob(
  all: StageOption[],
  current: string,
  columns: Array<{ stage: string }> | undefined,
): StageOption[] {
  const inPipeline = new Set((columns ?? []).map((c) => c.stage));
  return all.filter(
    (s) => s.value !== current && (!s.value.startsWith("custom:") || inPipeline.has(s.value)),
  );
}

interface BaseProps {
  company: string;
  rows: ApplicationRow[];
  onClose(): void;
}

function StagePicker({
  options,
  value,
  onChange,
  idPrefix,
}: {
  options: StageOption[];
  value: string;
  onChange(v: string): void;
  idPrefix: string;
}) {
  return (
    <FormControl>
      <FormLabel id={`${idPrefix}-legend`}>Move to</FormLabel>
      <RadioGroup
        aria-labelledby={`${idPrefix}-legend`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((o) => (
          <FormControlLabel
            key={o.value}
            value={o.value}
            control={<Radio size="small" />}
            label={o.label}
          />
        ))}
      </RadioGroup>
    </FormControl>
  );
}

/** Screening move for one application (drawer header, kanban card menu). */
export function MoveSingle({
  company,
  application,
  onDone,
  onClose,
}: {
  company: string;
  application: ApplicationRow;
  onDone(): void;
  onClose(): void;
}) {
  const titleId = useId();
  const stages = useMovableStages(company);
  // A custom stage is offered only once the job's pipeline has loaded and holds it (the job's stage
  // template, H01); while it loads or if it fails, only the core stages show (U23 review L3).
  const pipeline = usePipelineColumns(company, application.jobId);
  const options = movableForJob(stages.data ?? [], application.stage, pipeline.data?.columns);
  const [target, setTarget] = useState("");
  const move = useMoveApplication(company);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!target) return;
    setError(null);
    try {
      await move.mutateAsync({ id: application.id, toStage: target });
      toast.success(
        `Moved ${application.number} to ${options.find((o) => o.value === target)?.label}`,
      );
      onDone();
    } catch (e) {
      setError(normalizeError(e).detail || "The move failed.");
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>Move {application.number}</DialogTitle>
      <DialogContent className="flex flex-col gap-3">
        <p className="m-0 text-sm text-ink-2">
          {application.candidateName} is in {application.stageLabel}.
        </p>
        {error ? <Alert severity="error">{error}</Alert> : null}
        <StagePicker options={options} value={target} onChange={setTarget} idPrefix="move" />
      </DialogContent>
      <DialogActions>
        <Button variant="text" onClick={onClose}>
          Cancel
        </Button>
        <Button
          variant="contained"
          disabled={!target || move.isPending}
          onClick={() => void submit()}
        >
          {move.isPending ? "Moving…" : "Move"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

/** Bulk screening move: one target for every ticked row, per-row results in the result dialog. */
export function MoveBulk({
  company,
  selection,
  rows,
  onDone,
  onClose,
}: BaseProps & { selection: Selection; onDone(r: BulkResult): void }) {
  const titleId = useId();
  const stages = useMovableStages(company);
  const [target, setTarget] = useState("");
  const run = useIdempotentMutation<{ toStage: string }, BulkResult>({
    mutationFn: (v, ctx) =>
      bulkMove(company, selectionBody(selection), v.toStage, ctx.idempotencyKey),
  });
  const count = selection.mode === "ids" ? selection.ids.length : selection.count;

  const submit = async () => {
    if (!target) return;
    try {
      onDone(await run.mutateAsync({ toStage: target }));
    } catch (e) {
      toastApiError(e, "The bulk move failed.");
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>Move {count} applications</DialogTitle>
      <DialogContent className="flex flex-col gap-3">
        <p className="m-0 text-sm text-ink-2">
          Applications past screening are skipped and listed in the result ({rows.length} shown on
          this page).
        </p>
        <StagePicker
          options={stages.data ?? []}
          value={target}
          onChange={setTarget}
          idPrefix="bulk-move"
        />
      </DialogContent>
      <DialogActions>
        <Button variant="text" onClick={onClose}>
          Cancel
        </Button>
        <Button
          variant="contained"
          disabled={!target || run.isPending}
          onClick={() => void submit()}
        >
          {run.isPending ? "Moving…" : `Move ${count}`}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
