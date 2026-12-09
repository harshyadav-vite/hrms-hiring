import type { PrintSheet } from "@/api/hooks/printing";
import { PrintPage } from "@/shared/components/print";
import { formatDate, formatDateTime, formatScore, formatTime } from "@/shared/utils/format";

/** Blank ruled lines for the panel's handwriting. */
export const NOTE_LINES = 12;

const heading = { fontFamily: "var(--font-heading)" } as const;
const MODE = { in_person: "In person", virtual: "Virtual" } as const;

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2 text-[10.5pt]">
      <dt className="w-28 shrink-0 text-neutral-600">{label}</dt>
      <dd className="m-0 font-medium break-words">{value || "—"}</dd>
    </div>
  );
}

function ScoreLine({ score }: { score: PrintSheet["testScore"] }) {
  if (!score) return null;
  const r = score.result;
  let text: string;
  if (!r) {
    text = `Not entered yet${score.maxMarks !== null ? ` (out of ${formatScore(score.maxMarks)})` : ""}`;
  } else if (!r.attended) {
    text = "Did not take the test";
  } else {
    text = `${formatScore(r.marks)} / ${formatScore(r.maxMarks)}`;
    if (r.passMarks !== null) text += ` · pass mark ${formatScore(r.passMarks)}`;
    if (r.setLabel) text += ` · ${r.setLabel}`;
  }
  return (
    <section aria-labelledby="sheet-score" className="mt-4 break-inside-avoid">
      <h3 id="sheet-score" className="m-0 mb-1 text-[12pt] font-semibold" style={heading}>
        Test score
      </h3>
      <p className="m-0 text-[11pt]">{text}</p>
      {r?.remark ? <p className="m-0 mt-1 text-[10pt] text-neutral-700">{r.remark}</p> : null}
    </section>
  );
}

/** One A4 interview sheet (H15): summary, test score, every answer, ruled space for notes. */
export function SheetView({ sheet }: { sheet: PrintSheet }) {
  const slot = sheet.slot;
  return (
    <PrintPage>
      <article aria-label={`Interview sheet for ${sheet.summary.candidateName}`}>
        <h2 className="m-0 text-[17pt] font-semibold" style={heading}>
          Interview sheet
        </h2>
        <p className="m-0 mt-0.5 text-[11pt]">
          {sheet.job.title} · {sheet.job.department}
        </p>
        {sheet.round || slot ? (
          <p className="m-0 text-[10.5pt] text-neutral-700">
            {sheet.round ? sheet.round.name : ""}
            {slot
              ? ` · ${formatDate(slot.startsAt)} ${formatTime(slot.startsAt)} (${slot.durationMinutes} min) · ${MODE[slot.mode]}${slot.venue ? `, ${slot.venue}` : ""}`
              : ""}
          </p>
        ) : null}

        <dl className="m-0 mt-3 grid grid-cols-2 gap-x-6 gap-y-1">
          <Fact label="Candidate" value={sheet.summary.candidateName} />
          <Fact label="Application no." value={sheet.number} />
          <Fact label="Email" value={sheet.summary.email} />
          <Fact label="Phone" value={sheet.summary.phone} />
          <Fact
            label="Applied on"
            value={sheet.summary.appliedAt ? formatDateTime(sheet.summary.appliedAt) : ""}
          />
        </dl>

        <ScoreLine score={sheet.testScore} />

        {sheet.sections.map((section) => (
          <section key={section.id} className="mt-4" aria-label={section.title}>
            <h3
              className="m-0 mb-1 border-b border-neutral-400 text-[12pt] font-semibold"
              style={heading}
            >
              {section.title}
            </h3>
            <dl className="m-0 flex flex-col gap-1">
              {section.items.map((item) => (
                <div key={item.id} className="break-inside-avoid text-[10.5pt]">
                  <dt className="text-neutral-600">{item.label}</dt>
                  <dd className="m-0">
                    {item.lines.map((line, i) => (
                      <span
                        key={`${item.id}-${i}`}
                        className="block whitespace-pre-wrap break-words"
                      >
                        {line}
                      </span>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}

        <section aria-label="Panel notes" className="mt-5 break-inside-avoid">
          <h3 className="m-0 text-[12pt] font-semibold" style={heading}>
            Panel notes
          </h3>
          <div className="mt-1" aria-hidden="true">
            {Array.from({ length: NOTE_LINES }, (_, i) => (
              <div key={i} className="print-note-line h-[8mm] border-b border-neutral-500" />
            ))}
          </div>
        </section>
      </article>
    </PrintPage>
  );
}
