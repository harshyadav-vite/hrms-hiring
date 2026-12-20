import { Button, FormControlLabel, Switch } from "@mui/material";
import { useId, useState } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import type { Question } from "../schema";
import { useBuilderUi } from "./context";
import { useBuilderLists } from "./lists";
import { LIMITS } from "./rules";
import { useBuilderStoreApi } from "./store";

/**
 * Education question setting (U55): "Suggest degrees from the Qualifications list". Turning it on copies up
 * to 100 active qualification names into the question (a snapshot, like the options of a choice question);
 * Refresh copies them again. Candidates still type any degree they like.
 */
export function DegreeSuggestionsEditor({
  question,
  disabled,
}: {
  question: Question;
  disabled: boolean;
}) {
  const store = useBuilderStoreApi();
  const { announce } = useBuilderUi();
  const lists = useBuilderLists();
  const hintId = useId();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!lists) return null;
  const saved = question.degreeSuggestions ?? [];
  const on = saved.length > 0;

  const load = async (turningOn: boolean) => {
    setBusy(true);
    setProblem(null);
    try {
      const names = (await lists.fetchQualificationNames()).slice(0, LIMITS.options);
      if (names.length === 0) {
        const text = turningOn
          ? "The Qualifications list is empty, so there is nothing to suggest yet."
          : "The Qualifications list is empty now. The suggestions on this question were left as they are.";
        setProblem(text);
        announce(text);
        return;
      }
      const res = store.getState().updateQuestion(question.id, { degreeSuggestions: names });
      announce(
        res.ok
          ? `${turningOn ? "Suggesting" : "Refreshed:"} ${names.length} ${names.length === 1 ? "degree" : "degrees"} from the Qualifications list.`
          : res.reason,
      );
    } catch {
      const text = "Could not load the Qualifications list. Try again.";
      setProblem(text);
      announce(text);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-3">
        <FormControlLabel
          label="Suggest degrees from the Qualifications list"
          disabled={disabled || busy}
          control={
            <Switch
              size="small"
              checked={on}
              slotProps={{ input: { "aria-describedby": hintId } }}
              onChange={(e) => {
                if (e.target.checked) {
                  void load(true);
                } else {
                  store.getState().updateQuestion(question.id, { degreeSuggestions: [] });
                  announce("Degree suggestions turned off.");
                }
              }}
            />
          }
        />
        {on ? (
          <Button
            size="small"
            variant="text"
            disabled={disabled || busy}
            onClick={() => void load(false)}
            startIcon={<Icon name="RefreshCw" decorative size={14} />}
          >
            Refresh
          </Button>
        ) : null}
      </div>
      <p id={hintId} className="m-0 text-ink-3">
        {on
          ? `${saved.length} ${saved.length === 1 ? "degree is" : "degrees are"} suggested as the candidate types. Any other degree can still be typed.`
          : "Candidates can still type any degree. Changes to the Qualifications list reach this form only when you refresh."}
      </p>
      {problem ? (
        <p role="alert" className="m-0 text-danger">
          {problem}
        </p>
      ) : null}
    </div>
  );
}
