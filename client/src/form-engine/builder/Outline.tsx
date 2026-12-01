// Left pane: the form as a list of sections and their questions. Click or Enter selects and scrolls to it.
import { Icon } from "@/shared/components/feedback/Icon";
import type { CheckResult } from "./check";
import { isLockedQuestion } from "./ops";
import { useBuilderStore, useBuilderStoreApi } from "./store";

function reveal(selector: string) {
  document.querySelector<HTMLElement>(selector)?.scrollIntoView?.({ block: "nearest" });
}

export function Outline({ check }: { check: CheckResult }) {
  const schema = useBuilderStore((s) => s.schema);
  const selection = useBuilderStore((s) => s.selection);
  const store = useBuilderStoreApi();

  return (
    <nav aria-label="Form outline">
      <ol className="m-0 flex list-none flex-col gap-2 p-0">
        {schema.sections.map((section, i) => {
          const sectionSelected = selection?.type === "section" && selection.id === section.id;
          return (
            <li key={section.id}>
              <button
                type="button"
                aria-current={sectionSelected ? "true" : undefined}
                onClick={() => {
                  store.getState().select({ type: "section", id: section.id });
                  reveal(`[data-section-id="${section.id}"]`);
                }}
                className="flex w-full cursor-pointer items-center gap-1 rounded-ui border-0 bg-transparent px-2 py-1 text-left font-semibold text-ink-1 hover:bg-surface-3"
              >
                <span className="min-w-0 flex-1 truncate">{section.title.trim() || `Section ${i + 1}`}</span>
                {check.byId.has(section.id) ? <Icon name="CircleAlert" label="Has problems" size={14} className="text-danger" /> : null}
              </button>
              <ol className="m-0 ml-3 flex list-none flex-col gap-0.5 border-l border-line p-0 pl-2">
                {section.items.map((q) => {
                  const selected = selection?.type === "question" && selection.id === q.id;
                  return (
                    <li key={q.id}>
                      <button
                        type="button"
                        aria-current={selected ? "true" : undefined}
                        onClick={() => {
                          store.getState().select({ type: "question", id: q.id }, { focus: true });
                          reveal(`[data-question-id="${q.id}"]`);
                        }}
                        className={`flex w-full cursor-pointer items-center gap-1 rounded-ui border-0 px-2 py-0.5 text-left text-ink-2 hover:bg-surface-3 ${selected ? "bg-surface-3" : "bg-transparent"}`}
                      >
                        <span className={`min-w-0 flex-1 truncate ${q.label.trim() ? "" : "italic"}`}>{q.label.trim() || "Untitled question"}</span>
                        {isLockedQuestion(q) ? <Icon name="Lock" label="Always included" size={12} /> : null}
                        {check.byId.has(q.id) ? <Icon name="CircleAlert" label="Has problems" size={14} className="text-danger" /> : null}
                      </button>
                    </li>
                  );
                })}
              </ol>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
