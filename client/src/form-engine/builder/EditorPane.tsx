// Centre pane: every section as a card; the selected question is open for editing, the rest are
// one-line summaries (Enter opens, Alt+Up/Down moves). Nothing here needs a mouse.
import { Button, Chip } from "@mui/material";
import { useId, type KeyboardEvent } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import type { Question, Section } from "../schema";
import { useBuilderActions } from "./actions";
import type { CheckResult } from "./check";
import { useBuilderUi } from "./context";
import { IconBtn, TextInput } from "./inputs";
import { LogicSection } from "./LogicEditor";
import { isLockedQuestion, isLockedSection } from "./ops";
import { QuestionEditor } from "./QuestionEditor";
import { questionRoom, sectionRoom } from "./limits";
import { LIMITS, TYPE_LABEL } from "./rules";
import { useBuilderStore, useBuilderStoreApi } from "./store";

export function focusRow(id: string): void {
  setTimeout(() => {
    document.querySelector<HTMLElement>(`[data-row-id="${id}"]`)?.focus();
  }, 0);
}

export function EditorPane({ check }: { check: CheckResult }) {
  const schema = useBuilderStore((s) => s.schema);
  const { kind, readOnly } = useBuilderUi();
  const store = useBuilderStoreApi();
  const addSectionRoom = sectionRoom(schema);
  const addSectionNoteId = useId();

  return (
    <div className="flex flex-col gap-4">
      {schema.sections.map((section, i) => (
        <SectionCard key={section.id} section={section} index={i} check={check} />
      ))}
      {schema.sections.length === 0 ? (
        <p className="m-0 rounded-ui border border-dashed border-line-strong p-4 text-ink-2">
          {kind === "checklist" ? "No documents asked for yet." : "No sections yet."}{" "}
          {readOnly ? null : "Add a section to start."}
        </p>
      ) : null}
      {!readOnly ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outlined"
            size="small"
            data-add-section
            disabled={!addSectionRoom.ok}
            aria-describedby={addSectionRoom.ok ? undefined : addSectionNoteId}
            startIcon={<Icon name="Plus" decorative size={14} />}
            onClick={() => {
              const res = store.getState().addSection();
              if (res.ok) focusSectionTitle(res.section.id);
            }}
          >
            {kind === "checklist" ? "Add upload section" : "Add section"}
          </Button>
          {addSectionRoom.ok ? null : (
            <span id={addSectionNoteId} className="text-ink-3">
              {addSectionRoom.reason}
            </span>
          )}
        </div>
      ) : null}
    </div>
  );
}

function focusSectionTitle(id: string) {
  setTimeout(() => document.querySelector<HTMLElement>(`[data-section-title="${id}"]`)?.focus(), 0);
}

function SectionCard({ section, index, check }: { section: Section; index: number; check: CheckResult }) {
  const headingId = useId();
  const store = useBuilderStoreApi();
  const actions = useBuilderActions();
  const { kind, readOnly } = useBuilderUi();
  const schema = useBuilderStore((s) => s.schema);
  const selection = useBuilderStore((s) => s.selection);
  const locked = isLockedSection(schema, section);
  const issues = check.byId.get(section.id) ?? [];
  const dupRoom = !sectionRoom(schema).ok ? sectionRoom(schema) : questionRoom(schema, section.items.length);
  const qRoom = questionRoom(schema);
  const addNoteId = useId();
  const isChecklist = kind === "checklist";

  return (
    <section
      aria-labelledby={headingId}
      data-section-id={section.id}
      className={`rounded-ui border bg-surface ${selection?.type === "section" && selection.id === section.id ? "border-focus" : "border-line"}`}
    >
      <header className="flex flex-col gap-2 border-b border-line p-3">
        <div className="flex items-center gap-2">
          <h3 id={headingId} className="m-0 text-[0.8125rem] font-semibold uppercase tracking-wide text-ink-3">
            {isChecklist ? "Upload section" : "Section"} {index + 1}
            {locked ? <span className="sr-only">. Always included</span> : null}
          </h3>
          {locked ? (
            <span className="flex items-center gap-1 text-ink-3">
              <Icon name="Lock" decorative size={14} />
              Always included
            </span>
          ) : null}
          <span className="flex-1" />
          {!readOnly && !locked ? (
            <>
              <IconBtn icon="ArrowUp" label={`Move section ${index + 1} up`} size={16} onClick={() => actions.stepSection(section.id, -1)} />
              <IconBtn icon="ArrowDown" label={`Move section ${index + 1} down`} size={16} onClick={() => actions.stepSection(section.id, 1)} />
              <IconBtn
                icon="Copy"
                label={`Duplicate section ${index + 1}`}
                size={16}
                disabled={!dupRoom.ok}
                {...(dupRoom.ok ? {} : { disabledReason: dupRoom.reason })}
                onClick={() => actions.duplicateSection(section.id)}
              />
              <IconBtn icon="Trash2" label={`Delete section ${index + 1}`} size={16} onClick={() => actions.deleteSection(section.id)} />
            </>
          ) : null}
        </div>
        {locked ? (
          <p className="m-0 font-medium text-ink-1">{section.title}</p>
        ) : (
          <>
            <TextInput
              label={isChecklist ? "Upload section title" : "Section title"}
              required
              maxLength={LIMITS.label}
              value={section.title}
              disabled={readOnly}
              inputRef={(el: HTMLInputElement | null) => {
                if (el) el.setAttribute("data-section-title", section.id);
              }}
              onChange={(t) => store.getState().updateSection(section.id, { title: t })}
              hint={isChecklist ? "For example: Educational certificates" : undefined}
            />
            <TextInput
              label="Description"
              maxLength={LIMITS.help}
              value={section.description ?? ""}
              disabled={readOnly}
              multiline
              hint="Optional"
              onChange={(t) => store.getState().updateSection(section.id, { description: t })}
            />
            {!isChecklist || (section.conditions?.all.length ?? 0) > 0 ? (
              <LogicSection section={section} disabled={readOnly} />
            ) : null}
          </>
        )}
        {issues.length > 0 ? <IssueList issues={issues.map((i) => i.message)} /> : null}
      </header>

      <ul className="m-0 flex list-none flex-col gap-2 p-3">
        {section.items.map((q) => (
          <QuestionRow key={q.id} question={q} sectionId={section.id} check={check} />
        ))}
      </ul>
      {!locked && !readOnly ? (
        <div className="px-3 pb-3">
          <Button
            size="small"
            variant="outlined"
            data-add-question={section.id}
            disabled={!qRoom.ok}
            aria-describedby={qRoom.ok ? undefined : addNoteId}
            startIcon={<Icon name="Plus" decorative size={14} />}
            onClick={() => {
              store.getState().addQuestion(section.id, isChecklist ? "file" : "short_text");
            }}
          >
            {isChecklist ? "Add item" : "Add question"}
          </Button>
          {qRoom.ok ? null : (
            <span id={addNoteId} className="ml-2 text-ink-3">
              {qRoom.reason}
            </span>
          )}
        </div>
      ) : null}
    </section>
  );
}

function IssueList({ issues }: { issues: string[] }) {
  return (
    <ul className="m-0 list-none p-0 text-danger">
      {issues.map((m) => (
        <li key={m} className="flex items-start gap-1">
          <Icon name="CircleAlert" decorative size={14} className="mt-0.5 shrink-0" />
          <span>{m}</span>
        </li>
      ))}
    </ul>
  );
}

function QuestionRow({ question, sectionId, check }: { question: Question; sectionId: string; check: CheckResult }) {
  const store = useBuilderStoreApi();
  const actions = useBuilderActions();
  const { readOnly } = useBuilderUi();
  const selected = useBuilderStore((s) => s.selection?.type === "question" && s.selection.id === question.id);
  const issues = check.byId.get(question.id) ?? [];
  const locked = isLockedQuestion(question);
  const name = question.label.trim() || "Untitled question";

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      actions.stepQuestion(question.id, e.key === "ArrowUp" ? -1 : 1);
      focusRow(question.id);
    }
    if (e.key === "Delete" && !readOnly && !locked) {
      e.preventDefault();
      actions.deleteQuestion(question.id);
    }
  };

  if (selected) {
    return (
      <li data-question-id={question.id} className="rounded-ui border border-focus bg-surface-2 p-3">
        <QuestionEditor
          question={question}
          sectionId={sectionId}
          onDone={() => {
            store.getState().select({ type: "section", id: sectionId });
            focusRow(question.id);
          }}
        />
        {issues.length > 0 ? <div className="mt-2"><IssueList issues={issues.map((i) => i.message)} /></div> : null}
      </li>
    );
  }

  return (
    <li data-question-id={question.id}>
      <button
        type="button"
        data-row-id={question.id}
        aria-expanded={false}
        onClick={() => store.getState().select({ type: "question", id: question.id }, { focus: true })}
        onKeyDown={onKeyDown}
        className="flex w-full cursor-pointer items-center gap-2 rounded-ui border border-line bg-surface px-3 py-1.5 text-left hover:bg-surface-2"
      >
        <span className="sr-only">Edit question:</span>
        {" "}
        <span className={`min-w-0 flex-1 truncate ${question.label.trim() ? "text-ink-1" : "italic text-ink-3"}`}>{name}</span>
        <Chip size="small" label={TYPE_LABEL[question.type]} />
        {question.required ? <Chip size="small" label="Required" /> : null}
        {question.knockout ? <Chip size="small" label="Knockout flag" /> : null}
        {question.conditions ? <Chip size="small" label="Conditional" /> : null}
        {locked ? (
          <span className="flex items-center gap-1 text-ink-3">
            <Icon name="Lock" decorative size={14} />
            Always included
          </span>
        ) : null}
        {issues.length > 0 ? (
          <span className="flex items-center gap-1 text-danger">
            <Icon name="CircleAlert" decorative size={14} />
            {issues.length === 1 ? "1 problem" : `${issues.length} problems`}
          </span>
        ) : null}
      </button>
    </li>
  );
}
