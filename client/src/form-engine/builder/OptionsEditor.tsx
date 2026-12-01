import { Button, FormControlLabel, Switch } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import type { Question } from "../schema";
import { IconBtn, TextInput } from "./inputs";
import { optionRoom } from "./limits";
import { LIMITS } from "./rules";
import { useBuilderStoreApi } from "./store";

/** Add, edit, remove and reorder the options of a choice question; "Other" for multiple choice. */
export function OptionsEditor({ question, disabled }: { question: Question; disabled: boolean }) {
  const store = useBuilderStoreApi();
  const options = question.options ?? [];
  const room = optionRoom(question);
  const [focusId, setFocusId] = useState<string | null>(null);
  const refs = useRef(new Map<string, HTMLInputElement | null>());

  useEffect(() => {
    if (!focusId) return;
    refs.current.get(focusId)?.focus();
    setFocusId(null);
  }, [focusId, options.length]);

  const add = () => {
    const res = store.getState().addOption(question.id);
    if (res.ok) setFocusId(res.option.id);
  };

  return (
    <fieldset className="m-0 min-w-0 border-0 p-0">
      <legend className="mb-1 p-0 text-[0.8125rem] font-semibold text-ink-2">Options</legend>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {options.map((o, i) => (
          <li key={o.id} className="flex items-start gap-1">
            <div className="flex-1">
              <TextInput
                label={`Option ${i + 1}`}
                maxLength={LIMITS.label}
                value={o.label}
                disabled={disabled}
                inputRef={(el: HTMLInputElement | null) => {
                  refs.current.set(o.id, el);
                }}
                onChange={(t) => store.getState().updateOption(question.id, o.id, t)}
              />
            </div>
            <div className="flex pt-1">
              <IconBtn icon="ArrowUp" label={`Move option ${i + 1} up`} size={16} disabled={disabled || i === 0} onClick={() => store.getState().moveOption(question.id, i, i - 1)} />
              <IconBtn icon="ArrowDown" label={`Move option ${i + 1} down`} size={16} disabled={disabled || i === options.length - 1} onClick={() => store.getState().moveOption(question.id, i, i + 1)} />
              <IconBtn icon="X" label={`Remove option ${i + 1}`} size={16} disabled={disabled || options.length <= 1} onClick={() => store.getState().removeOption(question.id, o.id)} />
            </div>
          </li>
        ))}
        {question.type === "multiple_choice" && question.allowOther ? (
          <li className="text-ink-3">
            <span className="italic">Other (the candidate types their own answer)</span>
          </li>
        ) : null}
      </ul>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <Button size="small" variant="outlined" disabled={disabled || !room.ok} onClick={add} startIcon={<Icon name="Plus" decorative size={14} />}>
          Add option
        </Button>
        {room.ok ? null : <span className="text-ink-3">{room.reason}</span>}
        {question.type === "multiple_choice" ? (
          <FormControlLabel
            label='Allow "Other"'
            disabled={disabled}
            control={<Switch size="small" checked={Boolean(question.allowOther)} onChange={(e) => store.getState().updateQuestion(question.id, { allowOther: e.target.checked })} />}
          />
        ) : null}
      </div>
    </fieldset>
  );
}
