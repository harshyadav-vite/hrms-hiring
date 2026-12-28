import { zodResolver } from "@hookform/resolvers/zod";
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import type { ApplicationRow } from "@/api/hooks/applications";
import {
  applyFieldErrors,
  normalizeError,
  toastApiError,
  useIdempotentMutation,
} from "@/api/errors";
import {
  bulkScheduleInterviews,
  previewBulkSlots,
  type BulkScheduleResult,
  type SlotPreview,
  type SlotPreviewRow,
} from "@/api/hooks/interviews";
import { useJob } from "@/api/hooks/jobs";
import { usePermission } from "@/shared/auth";
import { selectionBody, selectionCount, type Selection } from "@/shared/components/bulk";
import {
  DateField,
  SelectField,
  TextField,
  TimeField,
  focusFirstInvalid,
} from "@/shared/components/fields";
import { parseTimeText } from "@/shared/components/fields/parsers";
import { Icon } from "@/shared/components/feedback";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatDate, formatTime } from "@/shared/utils/format";
import { bulkSchema, splitAddresses, type BulkFormValues } from "../schemas";
import { isoToIst, istToIso, minutesOf } from "../time";
import { MailFields } from "@/shared/components/mail";
import { PlaceFields } from "./PlaceFields";

interface Props {
  company: string;
  selection: Selection;
  rows: ApplicationRow[];
  onDone(r: BulkScheduleResult): void;
  onClose(): void;
}

interface SlotRow {
  applicationId: string;
  number: string;
  candidateName: string;
  eligible: boolean;
  reason: string;
}

/** A start time the recruiter can retype ("2:30 pm"); the value is 24-hour "HH:mm". */
function SlotTimeInput({
  value,
  label,
  onChange,
}: {
  value: string;
  label: string;
  onChange(hhmm: string): void;
}) {
  const [text, setText] = useState(formatTime(value));
  const [bad, setBad] = useState(false);
  useEffect(() => {
    setText(formatTime(value));
    setBad(false);
  }, [value]);
  return (
    <input
      aria-label={label}
      aria-invalid={bad}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const parsed = parseTimeText(text);
        if (parsed.kind === "ok") {
          setBad(false);
          onChange(parsed.value);
        } else {
          setBad(true);
        }
      }}
      className={`w-24 rounded border px-1.5 py-1 text-sm ${bad ? "border-danger" : "border-line"}`}
    />
  );
}

function SortableSlotRow({
  row,
  index,
  total,
  time,
  gap,
  onTime,
  onMove,
}: {
  row: SlotRow;
  index: number;
  total: number;
  time: string;
  gap: number;
  onTime(hhmm: string): void;
  onMove(delta: -1 | 1): void;
}) {
  const sortable = useSortable({ id: row.applicationId });
  const transform = sortable.transform
    ? `translate3d(${Math.round(sortable.transform.x)}px, ${Math.round(sortable.transform.y)}px, 0)`
    : undefined;
  const endMinutes = minutesOf(time) + gap;
  const end = `${String(Math.floor(endMinutes / 60) % 24).padStart(2, "0")}:${String(endMinutes % 60).padStart(2, "0")}`;
  return (
    <tr
      ref={sortable.setNodeRef}
      style={{ transform, transition: sortable.transition ?? undefined }}
      className={sortable.isDragging ? "bg-surface-3" : undefined}
    >
      <td className="whitespace-nowrap py-1 pr-1">
        <button
          type="button"
          ref={sortable.setActivatorNodeRef}
          {...sortable.attributes}
          {...sortable.listeners}
          aria-label={`Drag ${row.candidateName} to reorder`}
          className="cursor-grab touch-none rounded border-0 bg-transparent p-1 text-ink-3"
        >
          <Icon name="ChevronsUpDown" decorative size={14} />
        </button>
        <button
          type="button"
          aria-label={`Move ${row.candidateName} up`}
          disabled={index === 0}
          onClick={() => onMove(-1)}
          className="rounded border-0 bg-transparent p-1 text-ink-3 disabled:opacity-30"
        >
          <Icon name="ArrowUp" decorative size={14} />
        </button>
        <button
          type="button"
          aria-label={`Move ${row.candidateName} down`}
          disabled={index === total - 1}
          onClick={() => onMove(1)}
          className="rounded border-0 bg-transparent p-1 text-ink-3 disabled:opacity-30"
        >
          <Icon name="ArrowDown" decorative size={14} />
        </button>
      </td>
      <td className="py-1 pr-2 text-ink-3">{index + 1}</td>
      <td className="py-1 pr-2">
        <span className="font-medium">{row.candidateName}</span>
        <span className="ml-2 font-mono text-xs text-ink-3">{row.number}</span>
      </td>
      <td className="py-1 pr-2">
        <SlotTimeInput
          value={time}
          label={`Start time for ${row.candidateName}`}
          onChange={onTime}
        />
      </td>
      <td className="py-1 text-ink-2">{formatTime(end)}</td>
    </tr>
  );
}

/**
 * Schedule a day of interviews (H04): first slot + gap, an optional break window, the slots shown
 * computed in the order of the list (drag, or the arrows, to reorder; retype a time to change it),
 * then one invitation per candidate. One interview day (batch) is created per send.
 */
export function ScheduleBulkDialog({ company, selection, rows, onDone, onClose }: Props) {
  const titleId = useId();
  const canHistory = usePermission("messages.history.view");
  const count = selectionCount(selection);
  const firstRow = rows[0];
  const job = useJob(company, firstRow?.jobId ?? "");
  const rounds = job.data?.rounds ?? [];
  const [formError, setFormError] = useState<string | null>(null);
  const [preview, setPreview] = useState<SlotPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  // True from the moment an input changes until the server has answered: edits and Send wait.
  const [computing, setComputing] = useState(false);
  // The order and times the recruiter sees; `times[i]` belongs to the i-th eligible row.
  const [order, setOrder] = useState<SlotRow[]>([]);
  const [times, setTimes] = useState<string[]>([]);
  const orderRef = useRef<SlotRow[]>([]);
  orderRef.current = order;

  const form = useForm<BulkFormValues>({
    resolver: zodResolver(bulkSchema),
    defaultValues: {
      roundNo: "",
      date: "",
      firstSlot: "",
      gapMinutes: "30",
      breakStart: "",
      breakEnd: "",
      mode: "in_person",
      venue: "",
      meetingUrl: "",
      candidateNote: "",
      senderId: "",
      cc: "",
      bcc: "",
    },
  });
  const onlyRound = rounds.length === 1 ? String(rounds[0]?.no) : "";
  useEffect(() => {
    if (onlyRound && !form.getValues("roundNo")) form.setValue("roundNo", onlyRound);
  }, [onlyRound, form]);

  const [roundNo, date, firstSlot, gapMinutes, breakStart, breakEnd, mode] = useWatch({
    control: form.control,
    name: ["roundNo", "date", "firstSlot", "gapMinutes", "breakStart", "breakEnd", "mode"],
  });
  const gap = Number(gapMinutes);
  const breakOk = (!breakStart && !breakEnd) || (breakStart && breakEnd);
  const canPreview =
    Boolean(roundNo && date && firstSlot) &&
    /^\d+$/.test(gapMinutes) &&
    gap >= 5 &&
    gap <= 240 &&
    Boolean(breakOk) &&
    (!breakStart || !breakEnd || minutesOf(breakEnd) > minutesOf(breakStart));

  // Compute the slots on the server whenever the schedule inputs change (debounced).
  const sel = useMemo(() => JSON.stringify(selectionBody(selection)), [selection]);
  useEffect(() => {
    if (!canPreview) {
      setComputing(false);
      return;
    }
    setComputing(true);
    let cancelled = false;
    const timer = setTimeout(() => {
      const current = orderRef.current;
      const body =
        current.length > 0
          ? { ids: current.map((r) => r.applicationId) }
          : (JSON.parse(sel) as ReturnType<typeof selectionBody>);
      previewBulkSlots(company, body, {
        roundNo: Number(roundNo),
        date,
        mode,
        firstSlot,
        gapMinutes: gap,
        ...(breakStart && breakEnd ? { breakStart, breakEnd } : {}),
      })
        .then((p) => {
          if (cancelled) return;
          setPreview(p);
          setPreviewError(null);
          setComputing(false);
          const eligible = p.slots.filter((s) => s.eligible && s.startsAt);
          const rest = p.slots.filter((s) => !s.eligible || !s.startsAt);
          const asRow = (s: SlotPreviewRow): SlotRow => ({
            applicationId: s.applicationId,
            number: s.number,
            candidateName: s.candidateName,
            eligible: s.eligible,
            reason: s.reason,
          });
          setOrder([...eligible, ...rest].map(asRow));
          setTimes(eligible.map((s) => isoToIst(s.startsAt ?? "").time));
        })
        .catch((e: unknown) => {
          if (cancelled) return;
          setPreviewError(normalizeError(e).detail || "The slots could not be worked out.");
          setComputing(false);
        });
    }, 350);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // `order` is read through a ref on purpose: reordering must not recompute the times.
  }, [company, canPreview, roundNo, date, firstSlot, gap, breakStart, breakEnd, mode, sel]);

  const eligibleRows = order.filter((r) => r.eligible);
  const skipped = order.filter((r) => !r.eligible);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const moveEligible = (from: number, to: number) => {
    if (to < 0 || to >= eligibleRows.length) return;
    const moved = arrayMove(eligibleRows, from, to);
    setOrder([...moved, ...skipped]);
  };
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const from = eligibleRows.findIndex((r) => r.applicationId === e.active.id);
    const to = eligibleRows.findIndex((r) => r.applicationId === e.over?.id);
    if (from >= 0 && to >= 0) moveEligible(from, to);
  };

  const send = useIdempotentMutation<{ values: BulkFormValues }, BulkScheduleResult>({
    mutationFn: ({ values: v }, ctx) =>
      bulkScheduleInterviews(
        company,
        { ids: order.map((r) => r.applicationId) },
        {
          roundNo: Number(v.roundNo),
          date: v.date,
          firstSlot: v.firstSlot,
          gapMinutes: Number(v.gapMinutes),
          ...(v.breakStart && v.breakEnd ? { breakStart: v.breakStart, breakEnd: v.breakEnd } : {}),
          mode: v.mode,
          ...(v.mode === "in_person"
            ? { venue: v.venue.trim() }
            : { meetingUrl: v.meetingUrl.trim() }),
          candidateNote: v.candidateNote.trim(),
          senderId: v.senderId || null,
          cc: splitAddresses(v.cc),
          bcc: splitAddresses(v.bcc),
          slots: eligibleRows.map((r, i) => ({
            applicationId: r.applicationId,
            startsAt: istToIso(v.date, times[i] ?? v.firstSlot),
          })),
        },
        ctx.idempotencyKey,
      ),
  });

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      if (eligibleRows.length === 0) {
        setFormError("No one in this selection can be scheduled for that round.");
        return;
      }
      try {
        const result = await send.mutateAsync({ values });
        if (result.failed === 0) toast.success(`${result.succeeded} invitations sent`);
        onDone(result);
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) {
          toastApiError(e, "The bulk schedule failed.");
          setFormError(normalizeError(e).detail || "The bulk schedule failed.");
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const mailIds = useMemo(() => order.map((r) => r.applicationId), [order]);
  const dateLabel = date ? formatDate(date) : "";

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="lg"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>Schedule interviews for {count} applicants</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="flex flex-col gap-3">
              {formError ? <Alert severity="error">{formError}</Alert> : null}
              {preview?.jobTitle ? (
                <p className="m-0 text-sm text-ink-2">{preview.jobTitle}</p>
              ) : null}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <SelectField<BulkFormValues>
                  name="roundNo"
                  label="Round"
                  required
                  placeholder={job.isLoading ? "Loading rounds…" : "Choose the round"}
                  options={rounds.map((r) => ({ value: String(r.no), label: r.name }))}
                />
                <DateField<BulkFormValues> name="date" label="Date" required />
              </div>
              <PlaceFields company={company} withNote />
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <TimeField<BulkFormValues> name="firstSlot" label="First slot" required />
                <TextField<BulkFormValues>
                  name="gapMinutes"
                  label="Gap between slots (minutes)"
                  required
                  inputMode="numeric"
                  hint="Each candidate's slot is this long, for example 30."
                />
                <TimeField<BulkFormValues>
                  name="breakStart"
                  label="Break starts (optional)"
                  hint="For example 01:00 PM"
                />
                <TimeField<BulkFormValues>
                  name="breakEnd"
                  label="Break ends"
                  hint="Slots resume here"
                />
              </div>
            </div>
            <div className="flex min-w-0 flex-col gap-3">
              <section aria-label="Slots" className="flex flex-col gap-1">
                <h3 className="m-0 text-sm font-semibold">
                  Slots{dateLabel ? ` on ${dateLabel}` : ""}
                </h3>
                {previewError ? <Alert severity="error">{previewError}</Alert> : null}
                {computing ? (
                  <p role="status" className="m-0 text-sm text-ink-3">
                    Working out the slots…
                  </p>
                ) : null}
                {!canPreview ? (
                  <p className="m-0 text-sm text-ink-3">
                    Fill in the round, date, first slot and gap to see the slots.
                  </p>
                ) : eligibleRows.length === 0 && preview ? (
                  <Alert severity="warning">No one in this selection can be scheduled.</Alert>
                ) : (
                  <div className="max-h-[32vh] overflow-auto rounded border border-line px-2">
                    <DndContext
                      sensors={sensors}
                      collisionDetection={closestCenter}
                      onDragEnd={onDragEnd}
                    >
                      <SortableContext
                        items={eligibleRows.map((r) => r.applicationId)}
                        strategy={verticalListSortingStrategy}
                      >
                        <table className="w-full border-collapse text-left text-sm">
                          <thead>
                            <tr className="text-xs text-ink-3">
                              <th scope="col" className="py-1 font-normal">
                                <span className="sr-only">Order</span>
                              </th>
                              <th scope="col" className="py-1 font-normal">
                                #
                              </th>
                              <th scope="col" className="py-1 font-normal">
                                Candidate
                              </th>
                              <th scope="col" className="py-1 font-normal">
                                Starts
                              </th>
                              <th scope="col" className="py-1 font-normal">
                                Ends
                              </th>
                            </tr>
                          </thead>
                          <tbody>
                            {eligibleRows.map((r, i) => (
                              <SortableSlotRow
                                key={r.applicationId}
                                row={r}
                                index={i}
                                total={eligibleRows.length}
                                time={times[i] ?? ""}
                                gap={gap}
                                onTime={(hhmm) =>
                                  setTimes((prev) => prev.map((t, j) => (j === i ? hhmm : t)))
                                }
                                onMove={(delta) => moveEligible(i, i + delta)}
                              />
                            ))}
                          </tbody>
                        </table>
                      </SortableContext>
                    </DndContext>
                  </div>
                )}
                {skipped.length > 0 ? (
                  <Alert severity="warning">
                    <strong>{skipped.length} cannot be scheduled:</strong>{" "}
                    {skipped.map((r) => `${r.candidateName || r.number} (${r.reason})`).join("; ")}
                  </Alert>
                ) : null}
              </section>
              <MailFields
                company={company}
                applicationIds={mailIds.length > 0 ? mailIds : rows.map((r) => r.id)}
                emailType="interview_invitation"
                what="an interview invitation"
              />
            </div>
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <SentHistoryIcon
              company={company}
              applicationIds={mailIds.length > 0 ? mailIds : rows.map((r) => r.id)}
              emailType="interview_invitation"
              canView={canHistory}
            />
            <Button
              type="submit"
              variant="contained"
              disabled={send.isPending || computing || eligibleRows.length === 0}
            >
              {send.isPending
                ? "Sending…"
                : `Send ${eligibleRows.length} ${eligibleRows.length === 1 ? "invitation" : "invitations"}`}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
