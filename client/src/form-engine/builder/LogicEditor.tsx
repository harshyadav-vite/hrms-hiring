// "Show this question / section only if..." editor. One AND-group of conditions (F10, AS-12); the
// question picker lists only questions that come EARLIER in the form, and the operator list and value
// input follow the type of the picked question.
import { Button } from "@mui/material";
import { Icon } from "@/shared/components/feedback/Icon";
import type { Condition, ConditionGroup, Question, Section } from "../schema";
import { IconBtn, Fieldset, SelectInput } from "./inputs";
import { conditionRoom } from "./limits";
import { OP_LABEL, opsFor, TYPE_LABEL } from "./rules";
import { useBuilderStore, useBuilderStoreApi } from "./store";
import { ValueEditor } from "./ValueEditor";

type Props =
  | { question: Question; sectionId: string; disabled: boolean }
  | { section: Section; disabled: boolean };

/** Questions a condition on this owner may depend on: everything before it, in form order. */
export function earlierQuestions(
  schema: { sections: Section[] },
  owner: { question: string } | { section: string },
): Question[] {
  const out: Question[] = [];
  for (const s of schema.sections) {
    if ("section" in owner && s.id === owner.section) return out;
    for (const q of s.items) {
      if ("question" in owner && q.id === owner.question) return out;
      out.push(q);
    }
  }
  return out;
}

export function LogicSection(props: Props) {
  const store = useBuilderStoreApi();
  const schema = useBuilderStore((s) => s.schema);
  const isSection = "section" in props;
  const ownerId = isSection ? props.section.id : props.question.id;
  const group: ConditionGroup | null | undefined = isSection ? props.section.conditions : props.question.conditions;
  const conditions = group?.all ?? [];
  const candidates = earlierQuestions(schema, isSection ? { section: ownerId } : { question: ownerId });
  const noun = isSection ? "section" : "question";
  const room = conditionRoom(group);


  const save = (all: Condition[]) => {
    const next: ConditionGroup | null = all.length > 0 ? { all } : null;
    if (isSection) store.getState().updateSection(ownerId, { conditions: next });
    else store.getState().updateQuestion(ownerId, { conditions: next });
  };
  const patch = (i: number, change: Partial<Condition>) => save(conditions.map((c, j) => (j === i ? { ...c, ...change } : c)));

  const add = () => {
    const first = candidates[0];
    if (!first) return;
    const op = opsFor(first.type)[0] ?? "is_answered";
    save([...conditions, { questionId: first.id, op }]);
  };

  return (
    <Fieldset legend={`Show this ${noun} only if…`}>
      {conditions.length > 0 ? <p className="m-0 mb-2 text-ink-2">All of these are true:</p> : null}
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {conditions.map((c, i) => {
          const ref = schema.sections.flatMap((s) => s.items).find((q) => q.id === c.questionId);
          const ops = ref ? opsFor(ref.type) : [];
          const name = `Condition ${i + 1}`;
          const pickerQuestions = ref && !candidates.some((q) => q.id === ref.id) ? [...candidates, ref] : candidates;
          return (
            <li key={i} className="grid grid-cols-1 items-start gap-2 rounded-ui bg-surface-2 p-2 md:grid-cols-[1fr_11rem_1fr_auto]">
              <SelectInput
                label={`${name} question`}
                value={ref ? c.questionId : ""}
                placeholder="Question was deleted"
                disabled={props.disabled}
                onChange={(id) => {
                  const picked = candidates.find((q) => q.id === id);
                  if (!picked) return;
                  const op = opsFor(picked.type).includes(c.op) ? c.op : (opsFor(picked.type)[0] ?? "is_answered");
                  patch(i, { questionId: id, op, value: undefined });
                }}
                options={pickerQuestions.map((q) => ({
                  value: q.id,
                  label: `${q.label.trim() || "Untitled question"} (${TYPE_LABEL[q.type]})`,
                  disabled: !candidates.some((x) => x.id === q.id),
                }))}
              />
              <SelectInput
                label={`${name} test`}
                value={ops.includes(c.op) ? c.op : ""}
                placeholder="Pick again"
                disabled={props.disabled || !ref}
                onChange={(op) => patch(i, { op, value: undefined })}
                options={ops.map((op) => ({ value: op, label: OP_LABEL[op] }))}
              />
              {ref ? (
                <ValueEditor
                  target={ref}
                  op={c.op}
                  value={c.value}
                  name={name}
                  disabled={props.disabled}
                  onChange={(value) => patch(i, { value })}
                />
              ) : (
                <span />
              )}
              {!props.disabled ? <IconBtn icon="X" label={`Remove ${name.toLowerCase()}`} onClick={() => save(conditions.filter((_, j) => j !== i))} /> : <span />}
            </li>
          );
        })}
      </ul>
      {!props.disabled ? (
        <div className="mt-2">
          <Button size="small" variant="outlined" disabled={candidates.length === 0 || !room.ok} onClick={add} startIcon={<Icon name="Plus" decorative size={14} />}>
            {conditions.length === 0 ? "Add a condition" : "Add another condition"}
          </Button>
          {candidates.length === 0 ? <span className="ml-2 text-ink-3">There is no earlier question to depend on.</span> : null}
          {room.ok ? null : <span className="ml-2 text-ink-3">{room.reason}</span>}
        </div>
      ) : null}
    </Fieldset>
  );
}
