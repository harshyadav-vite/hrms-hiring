import { Button, Divider, FormControlLabel, Menu, MenuItem, Switch } from "@mui/material";
import { useEffect, useId, useRef, useState } from "react";
import { useConfirm } from "@/shared/components/confirm";
import { Icon } from "@/shared/components/feedback/Icon";
import type { OptionSource, Question } from "../schema";
import { useBuilderUi } from "./context";
import { IconBtn, TextInput } from "./inputs";
import { optionRoom } from "./limits";
import { useBuilderLists } from "./lists";
import { overflow, qualificationsSource, QUALIFICATIONS_NAME } from "./optionSource";
import { LIMITS } from "./rules";
import { useBuilderStoreApi } from "./store";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Add, edit, remove and reorder the options of a choice question; "Other" for multiple choice. */
export function OptionsEditor({ question, disabled }: { question: Question; disabled: boolean }) {
  const store = useBuilderStoreApi();
  const { announce } = useBuilderUi();
  const lists = useBuilderLists();
  const confirm = useConfirm();
  const menuId = useId();
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const source = question.optionSource;
  const options = question.options ?? [];
  const room = optionRoom(question);
  const [focusId, setFocusId] = useState<string | null>(null);
  const refs = useRef(new Map<string, HTMLInputElement | null>());

  useEffect(() => {
    if (!focusId) return;
    refs.current.get(focusId)?.focus();
    setFocusId(null);
  }, [focusId, options.length]);

  /** Any hand edit of the options breaks the link to the list; say so once. */
  const unlinkNotice = () => {
    if (source) announce(`Options edited by hand, so this question is no longer linked to ${source.name}.`);
  };

  const add = () => {
    unlinkNotice();
    const res = store.getState().addOption(question.id);
    if (res.ok) setFocusId(res.option.id);
  };

  /** Copy the current items of a list into the question (Fill from a list and Refresh). */
  const copyFrom = async (target: OptionSource, refresh: boolean) => {
    if (!lists) return;
    setMenuAnchor(null);
    setProblem(null);
    if (!refresh && options.some((o) => o.label.trim() !== "")) {
      const ok = await confirm({
        title: `Replace the options with ${target.name}?`,
        body: <>The options you have now are replaced by the items of this list. You can undo this with Ctrl+Z.</>,
        confirmLabel: "Replace options",
        tone: "danger",
      });
      if (!ok) return;
    }
    setBusy(true);
    try {
      const fetched = await lists.fetchItems(target);
      const res = store.getState().fillFromList(question.id, { ...target, name: fetched.name || target.name }, fetched.items);
      if (!res.ok) {
        setProblem(res.reason);
        announce(res.reason);
        return;
      }
      const extra = overflow(fetched.items);
      const cut = extra > 0 ? ` Only the first ${LIMITS.options} items fit; ${plural(extra, "item was", "items were")} left out.` : "";
      announce(
        refresh
          ? res.added + res.removed + res.renamed === 0
            ? `${fetched.name} has not changed.${cut}`
            : `Refreshed from ${fetched.name}: ${plural(res.added, "added", "added")}, ${plural(res.removed, "removed", "removed")}, ${plural(res.renamed, "renamed", "renamed")}.${cut}`
          : `Options filled from ${fetched.name}.${cut}`,
      );
      if (extra > 0) setProblem(`The list has ${fetched.items.length} items; a question holds at most ${LIMITS.options}.`);
    } catch {
      const text = refresh
        ? "Could not load the list. It may have been switched off or removed. Your options were not changed."
        : "Could not load that list. Try again.";
      setProblem(text);
      announce(text);
    } finally {
      setBusy(false);
    }
  };

  return (
    <fieldset className="m-0 min-w-0 border-0 p-0">
      <legend className="mb-1 p-0 text-[0.8125rem] font-semibold text-ink-2">Options</legend>
      {source ? (
        <div className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-ui bg-surface-2 px-2 py-1">
          <Icon name="Link" decorative size={14} />
          <span>
            From list: <strong>{source.name}</strong>
          </span>
          {lists ? (
            <Button size="small" variant="text" disabled={disabled || busy} onClick={() => void copyFrom(source, true)} startIcon={<Icon name="RefreshCw" decorative size={14} />}>
              Refresh
            </Button>
          ) : null}
          <Button
            size="small"
            variant="text"
            disabled={disabled || busy}
            onClick={() => {
              store.getState().unlinkList(question.id);
              announce(`Unlinked from ${source.name}. The options stay as they are.`);
            }}
          >
            Unlink
          </Button>
        </div>
      ) : null}
      {problem ? (
        <p role="alert" className="mb-2 mt-0 text-danger">
          {problem}
        </p>
      ) : null}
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
                onChange={(t) => {
                  unlinkNotice();
                  store.getState().updateOption(question.id, o.id, t);
                }}
              />
            </div>
            <div className="flex pt-1">
              <IconBtn icon="ArrowUp" label={`Move option ${i + 1} up`} size={16} disabled={disabled || i === 0} onClick={() => { unlinkNotice(); store.getState().moveOption(question.id, i, i - 1); }} />
              <IconBtn icon="ArrowDown" label={`Move option ${i + 1} down`} size={16} disabled={disabled || i === options.length - 1} onClick={() => { unlinkNotice(); store.getState().moveOption(question.id, i, i + 1); }} />
              <IconBtn icon="X" label={`Remove option ${i + 1}`} size={16} disabled={disabled || options.length <= 1} onClick={() => { unlinkNotice(); store.getState().removeOption(question.id, o.id); }} />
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
        {lists ? (
          <>
            <Button
              size="small"
              variant="outlined"
              disabled={disabled || busy}
              aria-haspopup="menu"
              aria-controls={menuAnchor ? menuId : undefined}
              aria-expanded={menuAnchor ? true : undefined}
              onClick={(e) => setMenuAnchor(e.currentTarget)}
              startIcon={<Icon name="Link" decorative size={14} />}
            >
              Fill from a list
            </Button>
            <Menu id={menuId} anchorEl={menuAnchor} open={Boolean(menuAnchor)} onClose={() => setMenuAnchor(null)}>
              <MenuItem onClick={() => void copyFrom(qualificationsSource(), false)}>{QUALIFICATIONS_NAME}</MenuItem>
              <Divider component="li" />
              {lists.answerLists.loading ? <MenuItem disabled>Loading lists...</MenuItem> : null}
              {lists.answerLists.failed ? <MenuItem disabled>Could not load the answer lists</MenuItem> : null}
              {!lists.answerLists.loading && !lists.answerLists.failed && lists.answerLists.lists.length === 0 ? (
                <MenuItem disabled>No answer lists yet</MenuItem>
              ) : null}
              {lists.answerLists.lists.map((l) => (
                <MenuItem key={l.id} onClick={() => void copyFrom({ type: "answerList", id: l.id, name: l.name }, false)}>
                  {l.name} ({plural(l.itemCount, "item", "items")})
                </MenuItem>
              ))}
            </Menu>
          </>
        ) : null}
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
