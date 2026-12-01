// FormBuilder: the Google-Forms-like editor for an application form or a document checklist.
// Controlled: it renders `value`, calls `onChange` (debounced 300 ms) after edits, and never talks to
// an API. Templates, Excel import and the live preview come in through props.
import { Button } from "@mui/material";
import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import type { FormSchema } from "../schema";
import { useBuilderActions } from "./actions";
import { checkSchema } from "./check";
import { BuilderUiContext, type BuilderUi } from "./context";
import { ImportQuestionsDialog, SaveTemplateDialog, TemplatePickerDialog } from "./Dialogs";
import { EditorPane } from "./EditorPane";
import { SelectInput } from "./inputs";
import { Outline } from "./Outline";
import type { FormKind } from "./rules";
import { BuilderStoreContext, createBuilderStore, useBuilderStore, useBuilderStoreApi, type BuilderStore } from "./store";

export interface FormBuilderProps {
  kind: "application" | "checklist";
  value: FormSchema;
  onChange: (next: FormSchema) => void;
  readOnly?: boolean;
  templates?: {
    list: () => Promise<{ id: string; name: string }[]>;
    load: (id: string) => Promise<FormSchema>;
    save?: (name: string, s: FormSchema) => Promise<void>;
  };
  importQuestions?: (file: File) => Promise<FormSchema["sections"]>;
  /** Right-hand live preview (U13 passes `FormRenderer mode="preview"`). Hidden on narrow screens behind a toggle. */
  renderPreview?: (schema: FormSchema) => ReactNode;
}

export function FormBuilder(props: FormBuilderProps) {
  // A different kind is a different form: start a fresh store.
  return <FormBuilderInner key={props.kind} {...props} />;
}

function FormBuilderInner(props: FormBuilderProps) {
  const { kind, value, onChange, readOnly = false } = props;
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);
  const lastEmitted = useRef<FormSchema | null>(null);
  const [store] = useState<BuilderStore>(() =>
    createBuilderStore({
      value,
      kind,
      emitRepair: !readOnly,
      onChange: (next) => {
        lastEmitted.current = next;
        onChangeRef.current(next);
      },
    }),
  );

  // Hand the emitter to the store while mounted; flush pending edits when leaving.
  useEffect(() => {
    store.getState().setOnChange((next) => {
      lastEmitted.current = next;
      onChangeRef.current(next);
    });
    return () => {
      store.getState().flush();
      store.getState().setOnChange(undefined);
    };
  }, [store]);

  // The host replaced the value (reload, version switch): follow it, unless it is our own echo.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (value !== lastEmitted.current && value !== store.getState().schema) store.getState().load(value);
  }, [value, store]);

  return (
    <BuilderStoreContext.Provider value={store}>
      <Shell {...props} kind={kind} readOnly={readOnly} />
    </BuilderStoreContext.Provider>
  );
}

function Shell(props: FormBuilderProps & { kind: FormKind; readOnly: boolean }) {
  const { kind, readOnly } = props;
  const store = useBuilderStoreApi();
  const schema = useBuilderStore((s) => s.schema);
  const notice = useBuilderStore((s) => s.notice);
  const [message, setMessage] = useState<{ text: string; n: number }>({ text: "", n: 0 });
  const [showPreview, setShowPreview] = useState(false);

  const announce = useCallback((text: string) => setMessage((m) => ({ text, n: m.n + 1 })), []);
  useEffect(() => {
    if (notice) announce(notice.text);
  }, [notice, announce]);

  const ui = useMemo<BuilderUi>(() => ({ kind, readOnly, announce }), [kind, readOnly, announce]);
  const deferred = useDeferredValue(schema);
  const check = useMemo(() => checkSchema(deferred), [deferred]);

  return (
    <BuilderUiContext.Provider value={ui}>
      <ShellBody {...props} check={check} message={message} showPreview={showPreview} setShowPreview={setShowPreview} schema={deferred} store={store} />
    </BuilderUiContext.Provider>
  );
}

function ShellBody(
  props: FormBuilderProps & {
    kind: FormKind;
    readOnly: boolean;
    check: ReturnType<typeof checkSchema>;
    message: { text: string; n: number };
    showPreview: boolean;
    setShowPreview: (v: boolean) => void;
    schema: FormSchema;
    store: BuilderStore;
  },
) {
  const { kind, readOnly, renderPreview, templates, importQuestions, check, message, showPreview, setShowPreview, schema, store } = props;
  const [dialog, setDialog] = useState<"template" | "save" | "import" | null>(null);
  const actions = useBuilderActions();
  const canUndo = useBuilderStore((s) => s.past.length > 0);
  const canRedo = useBuilderStore((s) => s.future.length > 0);
  const layout = useBuilderStore((s) => s.schema.settings.layout);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (readOnly) return;
    const target = e.target as HTMLElement;
    const editable = target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable;
    if (editable || !(e.ctrlKey || e.metaKey)) return;
    const key = e.key.toLowerCase();
    if (key === "z" && !e.shiftKey) {
      e.preventDefault();
      actions.undo();
    } else if (key === "y" || (key === "z" && e.shiftKey)) {
      e.preventDefault();
      actions.redo();
    }
  };

  const problems = check.errors;
  return (
    // The wrapper only listens for bubbling shortcuts; it is not itself interactive.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div className="flex flex-col gap-3" onKeyDown={onKeyDown}>
      <div role="toolbar" aria-label="Form builder tools" className="flex flex-wrap items-center gap-2 rounded-ui border border-line bg-surface px-2 py-1.5">
        {readOnly ? (
          <span className="flex items-center gap-1 text-ink-2">
            <Icon name="Lock" decorative size={14} />
            Read only
          </span>
        ) : (
          <>
            <Button size="small" variant="outlined" disabled={!canUndo} onClick={actions.undo} startIcon={<Icon name="History" decorative size={14} />}>
              Undo
            </Button>
            <Button size="small" variant="outlined" disabled={!canRedo} onClick={actions.redo}>
              Redo
            </Button>
            {kind === "application" ? (
              <div className="w-44">
                <SelectInput
                  label="Layout"
                  value={layout}
                  onChange={(l) => store.getState().setLayout(l)}
                  options={[
                    { value: "single", label: "One page" },
                    { value: "stepper", label: "Step by step" },
                  ]}
                />
              </div>
            ) : null}
            {templates ? (
              <Button size="small" variant="outlined" onClick={() => setDialog("template")} startIcon={<Icon name="LayoutTemplate" decorative size={14} />}>
                Start from template
              </Button>
            ) : null}
            {templates?.save ? (
              <Button size="small" variant="outlined" onClick={() => setDialog("save")}>
                Save as template
              </Button>
            ) : null}
            {importQuestions ? (
              <Button size="small" variant="outlined" onClick={() => setDialog("import")} startIcon={<Icon name="Upload" decorative size={14} />}>
                Import from Excel
              </Button>
            ) : null}
          </>
        )}
        <span className="flex-1" />
        <span className={problems > 0 ? "text-danger" : "text-ink-3"}>
          {problems > 0 ? `${problems} ${problems === 1 ? "problem" : "problems"} to fix` : "No problems found"}
        </span>
        {renderPreview ? (
          <Button
            size="small"
            variant="outlined"
            className="lg:hidden"
            aria-expanded={showPreview}
            aria-controls="u08-preview"
            onClick={() => setShowPreview(!showPreview)}
            startIcon={<Icon name="Eye" decorative size={14} />}
          >
            Preview
          </Button>
        ) : null}
      </div>

      <div className={`grid grid-cols-1 gap-3 ${renderPreview ? "lg:grid-cols-[15rem_minmax(0,1fr)_22rem]" : "lg:grid-cols-[15rem_minmax(0,1fr)]"}`}>
        <aside className="hidden max-h-[75vh] overflow-auto rounded-ui border border-line bg-surface p-2 lg:block" aria-label="Outline">
          <Outline check={check} />
        </aside>
        <div className="min-w-0">
          <EditorPane check={check} />
        </div>
        {renderPreview ? (
          <aside
            id="u08-preview"
            aria-label="Live preview"
            className={`${showPreview ? "block" : "hidden"} max-h-[75vh] overflow-auto rounded-ui border border-line bg-surface p-3 lg:block`}
          >
            {renderPreview(schema)}
          </aside>
        ) : null}
      </div>

      {templates ? <TemplatePickerDialog open={dialog === "template"} onClose={() => setDialog(null)} templates={templates} /> : null}
      {templates?.save ? <SaveTemplateDialog open={dialog === "save"} onClose={() => setDialog(null)} save={templates.save} /> : null}
      {importQuestions ? <ImportQuestionsDialog open={dialog === "import"} onClose={() => setDialog(null)} importQuestions={importQuestions} /> : null}

      <div role="status" aria-live="polite" className="sr-only">
        <span key={message.n}>{message.text}</span>
      </div>
    </div>
  );
}
