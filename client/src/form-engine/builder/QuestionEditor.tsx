// The open editor of one question: type, wording, help, required, options, validation and (C3) logic.
import { Button, FormControlLabel, Switch } from "@mui/material";
import { useEffect, useRef } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import { useConfirm } from "@/shared/components/confirm";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import type { Question, QuestionType } from "../schema";
import { useBuilderActions } from "./actions";
import { useBuilderUi } from "./context";
import { IconBtn, TextInput, SelectInput } from "./inputs";
import { questionStep } from "./nav";
import { DegreeSuggestionsEditor } from "./DegreeSuggestionsEditor";
import { OptionsEditor } from "./OptionsEditor";
import { questionRoom } from "./limits";
import { convertQuestion, LIMITS, OPTION_TYPES, TYPE_LABEL, typesFor } from "./rules";
import { useBuilderStore, useBuilderStoreApi } from "./store";
import { ValidationEditor } from "./ValidationEditor";
import { LogicSection } from "./LogicEditor";
import { KnockoutEditor } from "./KnockoutEditor";
import { isLockedQuestion } from "./ops";

interface Props {
  question: Question;
  sectionId: string;
  /** Collapse the editor and return focus to the question's row. */
  onDone: () => void;
}

export function QuestionEditor({ question, sectionId, onDone }: Props) {
  const store = useBuilderStoreApi();
  const { kind, readOnly, announce } = useBuilderUi();
  const actions = useBuilderActions();
  const confirm = useConfirm();
  const labelRef = useRef<HTMLInputElement>(null);
  const sections = useBuilderStore((s) => s.schema.sections);
  const focusRequest = useBuilderStore((s) => s.focusRequest);

  const locked = isLockedQuestion(question);
  const fullSchema = useBuilderStore((s) => s.schema);
  const copyRoom = questionRoom(fullSchema);
  const isDeclaration = question.system === "declaration";
  const disabledAll = readOnly || locked;
  const disabledLabel = readOnly || (locked && !isDeclaration);

  useEffect(() => {
    if (focusRequest?.id === question.id) labelRef.current?.focus();
  }, [focusRequest, question.id]);

  const changeType = async (to: QuestionType) => {
    if (to === question.type) return;
    const { lost } = convertQuestion(question, to);
    if (lost.length > 0) {
      const ok = await confirm({
        title: `Change to ${TYPE_LABEL[to]}?`,
        body: (
          <>
            This question will lose: {lost.join(", ")}. You can undo this with Ctrl+Z.
          </>
        ),
        confirmLabel: "Change type",
        tone: "danger",
      });
      if (!ok) return;
    }
    const res = store.getState().changeQuestionType(question.id, to);
    announce(res.ok ? `Question type changed to ${TYPE_LABEL[to]}.` : res.reason);
  };

  const otherSections = sections.filter(
    (s) => s.id !== sectionId && !(kind === "application" && s.id === "sdefault"),
  );
  const canUp = questionStep(store.getState().schema, question.id, -1) !== null;
  const canDown = questionStep(store.getState().schema, question.id, 1) !== null;

  return (
    // Ctrl+Enter bubbles from the fields inside; the wrapper itself is not interactive.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div
      className="flex flex-col gap-3"
      onKeyDown={onCtrlEnter(() => {
        store.getState().flush();
        onDone();
      })}
    >
      {locked ? (
        <p className="m-0 flex items-center gap-1 text-ink-3">
          <Icon name="Lock" decorative size={14} />
          <span>Always included{isDeclaration ? ". You can change the wording of the declaration." : "."}</span>
        </p>
      ) : null}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-[1fr_14rem]">
        <TextInput
          label="Question"
          required
          maxLength={LIMITS.label}
          value={question.label}
          disabled={disabledLabel}
          inputRef={labelRef}
          multiline={isDeclaration}
          onChange={(t) => store.getState().updateQuestion(question.id, { label: t })}
        />
        <SelectInput
          label="Type"
          value={question.type}
          disabled={disabledAll}
          onChange={(t) => void changeType(t)}
          options={typesFor(kind).map((t) => ({ value: t, label: TYPE_LABEL[t] }))}
        />
      </div>

      <TextInput
        label="Help text"
        maxLength={LIMITS.help}
        value={question.help ?? ""}
        disabled={disabledAll}
        hint="Optional. Shown under the question."
        onChange={(t) => store.getState().updateQuestion(question.id, { help: t })}
      />

      {question.type === "compensation" ? (
        <p className="m-0 flex items-center gap-1 rounded-ui bg-surface-2 px-2 py-1 text-ink-2">
          <Icon name="ShieldCheck" decorative size={14} />
          <span>Sensitive — hidden from most viewers</span>
        </p>
      ) : null}

      {OPTION_TYPES.has(question.type) ? <OptionsEditor question={question} disabled={disabledAll} /> : null}
      {question.type === "education" ? <DegreeSuggestionsEditor question={question} disabled={disabledAll} /> : null}

      <ValidationEditor
        question={question}
        disabled={disabledAll}
        onChange={(validation) => store.getState().updateQuestion(question.id, { validation })}
      />

      {!locked && kind === "application" ? <LogicSection question={question} sectionId={sectionId} disabled={readOnly} /> : null}
      {!locked && kind === "application" ? <KnockoutEditor question={question} disabled={readOnly} /> : null}

      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2">
        <FormControlLabel
          label="Required"
          disabled={disabledAll}
          control={
            <Switch
              size="small"
              checked={question.required}
              onChange={(e) => store.getState().updateQuestion(question.id, { required: e.target.checked })}
            />
          }
        />
        <span className="flex-1" />
        {!readOnly && !locked ? (
          <>
            <IconBtn icon="ArrowUp" label="Move question up" size={16} disabled={!canUp} onClick={() => actions.stepQuestion(question.id, -1)} />
            <IconBtn icon="ArrowDown" label="Move question down" size={16} disabled={!canDown} onClick={() => actions.stepQuestion(question.id, 1)} />
            {otherSections.length > 0 ? (
              <div className="w-44">
                <SelectInput
                  label="Move to section"
                  value=""
                  placeholder="Choose section"
                  onChange={(sid) => {
                    const target = sections.find((s) => s.id === sid);
                    const res = store.getState().moveQuestion(question.id, sid, target?.items.length ?? 0);
                    announce(res.ok ? `Moved to ${target?.title.trim() || "untitled section"}.` : res.reason);
                  }}
                  options={otherSections.map((s) => ({ value: s.id, label: s.title.trim() || "Untitled section" }))}
                />
              </div>
            ) : null}
            <IconBtn
              icon="Copy"
              label="Duplicate question"
              size={16}
              disabled={!copyRoom.ok}
              {...(copyRoom.ok ? {} : { disabledReason: copyRoom.reason })}
              onClick={() => actions.duplicateQuestion(question.id)}
            />
            <IconBtn icon="Trash2" label="Delete question" size={16} onClick={() => actions.deleteQuestion(question.id)} />
          </>
        ) : null}
        <Button size="small" variant="contained" onClick={() => { store.getState().flush(); onDone(); }}>
          Done
        </Button>
      </div>
    </div>
  );
}
