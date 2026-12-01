// User-level actions shared by the cards, the outline and the shortcuts: each runs a store action and
// tells assistive technology (and, after a delete, offers Undo) what happened.
import { useMemo } from "react";
import { toast } from "sonner";
import { useBuilderUi } from "./context";
import { describeQuestionPosition, describeSectionPosition, questionStep, sectionStep, type Step } from "./nav";
import { findQuestion, findSection, type DeletedRecord } from "./ops";
import { useBuilderStoreApi } from "./store";

/** Focus the first of these that exists and is enabled, after React has painted the change. */
export function focusFirst(selectors: string[]): void {
  setTimeout(() => {
    for (const sel of selectors) {
      const el = document.querySelector<HTMLElement>(sel);
      if (el && !(el as HTMLButtonElement).disabled) {
        el.focus();
        return;
      }
    }
  }, 0);
}

/** After undo/redo: if the focused control vanished or became disabled, land on something usable. */
function rescueFocus(): void {
  setTimeout(() => {
    const ae = document.activeElement as HTMLElement | null;
    if (ae && ae !== document.body && ae.isConnected && !(ae as HTMLButtonElement).disabled) return;
    focusFirst(["[data-builder-undo]", "[data-builder-redo]", "[data-add-section]"]);
  }, 0);
}

function deletedName(record: DeletedRecord): string {
  if (record.kind === "section") return record.section.title.trim() || "Untitled section";
  return record.question.label.trim() || "Untitled question";
}

export function useBuilderActions() {
  const store = useBuilderStoreApi();
  const { announce, readOnly } = useBuilderUi();

  return useMemo(() => {
    const s = () => store.getState();

    const afterDelete = (record: DeletedRecord) => {
      const what = record.kind === "section" ? "Section" : "Question";
      const name = deletedName(record);
      announce(`${what} ${name} deleted. Press Ctrl+Z to undo.`);
      toast(`${what} deleted: ${name}`, {
        duration: 8000,
        action: {
          label: "Undo",
          onClick: () => {
            const res = s().restoreDeleted(record);
            if (res.ok) {
              announce(`${what} ${name} restored.`);
              // the toast button is gone: put focus on what came back
              // (a restored question opens its editor and takes focus itself)
              if (record.kind === "section") focusFirst([`[data-section-title="${record.section.id}"]`, "[data-add-section]"]);
            }
          },
        },
      });
    };

    return {
      deleteQuestion(id: string) {
        if (readOnly) return;
        const found = findQuestion(s().schema, id);
        const neighbour = found ? (found.section.items[found.index + 1] ?? found.section.items[found.index - 1]) : undefined;
        const res = s().deleteQuestion(id);
        if (res.ok) {
          afterDelete(res.deleted);
          // collapse the editor, then focus the neighbouring question, else the section's Add button
          s().select({ type: "section", id: res.deleted.sectionId });
          focusFirst([...(neighbour ? [`[data-row-id="${neighbour.id}"]`] : []), `[data-add-question="${res.deleted.sectionId}"]`, "[data-add-section]"]);
        } else announce(res.reason);
      },
      deleteSection(id: string) {
        if (readOnly) return;
        const found = findSection(s().schema, id);
        const neighbour = found ? (s().schema.sections[found.index + 1] ?? s().schema.sections[found.index - 1]) : undefined;
        const res = s().deleteSection(id);
        if (res.ok) {
          afterDelete(res.deleted);
          focusFirst([...(neighbour ? [`[data-section-title="${neighbour.id}"]`] : []), "[data-add-section]"]);
        } else announce(res.reason);
      },
      duplicateQuestion(id: string) {
        if (readOnly) return;
        const res = s().duplicateQuestion(id);
        announce(res.ok ? "Question duplicated." : res.reason);
      },
      duplicateSection(id: string) {
        if (readOnly) return;
        const res = s().duplicateSection(id);
        announce(res.ok ? "Section duplicated." : res.reason);
      },
      /** Move a question one step; crosses into the neighbouring section at the edges. */
      stepQuestion(id: string, dir: Step) {
        if (readOnly) return;
        const target = questionStep(s().schema, id, dir);
        if (!target) {
          const q = findQuestion(s().schema, id)?.question;
          announce(q?.locked ? "Questions in the default block cannot be moved." : `Already at the ${dir === -1 ? "top" : "bottom"}.`);
          return;
        }
        const res = s().moveQuestion(id, target.sectionId, target.index);
        announce(res.ok ? `Moved to ${describeQuestionPosition(s().schema, id)}.` : res.reason);
      },
      stepSection(id: string, dir: Step) {
        if (readOnly) return;
        const to = sectionStep(s().schema, id, dir);
        if (to === null) {
          announce(findSection(s().schema, id) ? `Already at the ${dir === -1 ? "top" : "bottom"}.` : "");
          return;
        }
        const res = s().moveSection(id, to);
        announce(res.ok ? `Section moved to ${describeSectionPosition(s().schema, id)}.` : res.reason);
      },
      undo() {
        if (readOnly) return;
        announce(s().undo() ? "Undone." : "Nothing to undo.");
        rescueFocus();
      },
      redo() {
        if (readOnly) return;
        announce(s().redo() ? "Redone." : "Nothing to redo.");
        rescueFocus();
      },
    };
  }, [store, announce, readOnly]);
}
