import { EditorContent, useEditor, useEditorState } from "@tiptap/react";
import type { Editor } from "@tiptap/react";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { jobTextExtensions } from "./extensions";
import { LinkDialog } from "./LinkDialog";
import { normaliseHtml } from "./sanitize";

export interface RichTextEditorProps {
  /** Stored (sanitised) HTML. The editor is filled from it once; later changes are adopted when they differ. */
  value: string;
  /** The editor's HTML, or "" when it shows nothing. Not called for the first fill. */
  onChange(html: string): void;
  onBlur(): void;
  /** ids of the field: the editable area, its visible label and the text that describes it. */
  id: string;
  labelId: string;
  describedBy: string | undefined;
  invalid: boolean;
  required: boolean;
  /** Called with the editor once it exists (focus handling, tests). */
  onEditor?(editor: Editor | null): void;
  /** Called when an edit was refused for being far too large. */
  onRefused(): void;
}

interface ToolbarState {
  bold: boolean;
  italic: boolean;
  underline: boolean;
  h3: boolean;
  h4: boolean;
  bullet: boolean;
  ordered: boolean;
  link: boolean;
  canUndo: boolean;
  canRedo: boolean;
}

interface ToolButton {
  key: string;
  label: string;
  content: ReactNode;
  pressed?: boolean;
  disabled?: boolean;
  popup?: boolean;
  run(): void;
}

const BTN =
  "inline-flex h-8 min-w-8 items-center justify-center rounded border border-transparent px-2 text-sm text-ink-1 hover:bg-surface-3 disabled:cursor-not-allowed disabled:text-ink-4 aria-pressed:border-line-strong aria-pressed:bg-surface-3 aria-pressed:font-semibold";

/** Toolbar with one tab stop; arrow keys, Home and End move between the buttons (WAI-ARIA toolbar). */
function Toolbar({ buttons, controls }: { buttons: ToolButton[]; controls: string }) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const [current, setCurrent] = useState(0);
  const enabled = buttons.map((b) => !b.disabled);
  const move = (from: number, step: 1 | -1 | "first" | "last") => {
    const count = buttons.length;
    let next = step === "first" ? 0 : step === "last" ? count - 1 : from;
    for (let i = 0; i < count; i += 1) {
      if (typeof step === "number") next = (next + step + count) % count;
      else if (i > 0) next = step === "first" ? next + 1 : next - 1;
      if (next >= 0 && next < count && enabled[next]) break;
    }
    refs.current[next]?.focus();
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const keys: Record<string, 1 | -1 | "first" | "last"> = {
      ArrowRight: 1,
      ArrowLeft: -1,
      Home: "first",
      End: "last",
    };
    const step = keys[e.key];
    if (step === undefined) return;
    e.preventDefault();
    move(current, step);
  };
  // The tab stop sits on a button that can take it even when the current one becomes disabled.
  const stop = enabled[current] ? current : Math.max(0, enabled.indexOf(true));
  return (
    <div
      role="toolbar"
      aria-label="Text formatting"
      aria-controls={controls}
      className="flex flex-wrap items-center gap-1 rounded-t border border-b-0 border-line bg-surface-2 p-1"
      onKeyDown={onKeyDown}
    >
      {buttons.map((b, i) => (
        <button
          key={b.key}
          ref={(el) => {
            refs.current[i] = el;
          }}
          type="button"
          className={BTN}
          aria-label={b.label}
          aria-pressed={b.pressed}
          aria-haspopup={b.popup ? "dialog" : undefined}
          disabled={b.disabled}
          tabIndex={i === stop ? 0 : -1}
          onFocus={() => setCurrent(i)}
          onClick={b.run}
        >
          {b.content}
        </button>
      ))}
    </div>
  );
}

/** The editor's contenteditable element, or null while the view is not attached yet. */
function mountedDom(editor: Editor): HTMLElement | null {
  if (editor.isDestroyed) return null;
  try {
    return editor.view.dom;
  } catch {
    return null;
  }
}

/**
 * The editor's HTML ("" when empty), or null once the editor is destroyed. Tiptap's `destroy()` nulls
 * the schema, so `getHTML()` then throws "Cannot read properties of null (reading 'cached')".
 * `useEditor` destroys an editor on a 1 ms timer that its effect has to cancel; when React commits
 * the effects later than that (a busy page), an effect still holds the destroyed instance. Any other
 * error is a real fault in a live editor and is not swallowed.
 */
function currentHtml(editor: Editor): string | null {
  if (editor.isDestroyed) return null;
  return editor.isEmpty ? "" : editor.getHTML();
}

/** The Tiptap editor behind `RichTextField`. Loaded lazily: the public careers bundle never has it. */
export default function RichTextEditor(props: RichTextEditorProps) {
  const { onChange, onBlur, onEditor, onRefused, value } = props;
  const change = useRef(onChange);
  change.current = onChange;
  const blur = useRef(onBlur);
  blur.current = onBlur;
  const refused = useRef(onRefused);
  refused.current = onRefused;
  const [linkOpen, setLinkOpen] = useState(false);
  const linkRef = useRef<() => void>(() => undefined);

  const editor = useEditor({
    extensions: jobTextExtensions(() => refused.current()),
    content: value,
    editorProps: {
      attributes: {
        id: props.id,
        role: "textbox",
        "aria-multiline": "true",
        "aria-labelledby": props.labelId,
        ...(props.describedBy ? { "aria-describedby": props.describedBy } : {}),
        class: "rich-text min-h-32 max-h-[28rem] overflow-y-auto px-3 py-2 outline-none",
      },
      handleKeyDown: (_view, event) => {
        if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
          event.preventDefault();
          linkRef.current();
          return true;
        }
        return false;
      },
    },
    onUpdate: ({ editor: ed }) => {
      const html = currentHtml(ed);
      if (html !== null) change.current(html);
    },
    onBlur: () => blur.current(),
  });

  useEffect(() => {
    onEditor?.(editor);
    return () => onEditor?.(null);
  }, [editor, onEditor]);

  // aria attributes follow the field's state (they are set once at creation otherwise).
  // Tiptap 3 attaches the view only when EditorContent mounts, and `editor.view` throws until then;
  // whether this effect runs before or after that depends on React's commit timing, so apply now if
  // the view is there and again on the editor's "mount" event.
  useEffect(() => {
    if (!editor) return;
    const apply = () => {
      const el = mountedDom(editor);
      if (!el) return;
      el.setAttribute("aria-invalid", props.invalid ? "true" : "false");
      if (props.required) el.setAttribute("aria-required", "true");
      if (props.describedBy) el.setAttribute("aria-describedby", props.describedBy);
      else el.removeAttribute("aria-describedby");
    };
    apply();
    editor.on("mount", apply);
    return () => {
      editor.off("mount", apply);
    };
  }, [editor, props.invalid, props.required, props.describedBy]);

  // A value set from outside (form reset, a newer version) is adopted; what the editor itself wrote
  // compares equal and is left alone, so the cursor never jumps.
  useEffect(() => {
    if (!editor) return;
    const own = currentHtml(editor);
    if (own === null) return;
    if (normaliseHtml(own) !== normaliseHtml(value)) {
      editor.commands.setContent(value || "", { emitUpdate: false });
    }
  }, [editor, value]);

  const state = useEditorState({
    editor,
    selector: ({ editor: ed }): ToolbarState | null =>
      ed
        ? {
            bold: ed.isActive("bold"),
            italic: ed.isActive("italic"),
            underline: ed.isActive("underline"),
            h3: ed.isActive("heading", { level: 3 }),
            h4: ed.isActive("heading", { level: 4 }),
            bullet: ed.isActive("bulletList"),
            ordered: ed.isActive("orderedList"),
            link: ed.isActive("link"),
            canUndo: ed.can().undo(),
            canRedo: ed.can().redo(),
          }
        : null,
  });

  const [linkInit, setLinkInit] = useState({ href: "", askText: false });
  const openLink = useCallback(() => {
    if (!editor) return;
    const href = (editor.getAttributes("link").href as string | undefined) ?? "";
    setLinkInit({ href, askText: href === "" && editor.state.selection.empty });
    setLinkOpen(true);
  }, [editor]);
  linkRef.current = openLink;

  if (!editor || !state) {
    return (
      <div aria-busy="true" className="p-3 text-sm text-ink-3">
        Loading editor…
      </div>
    );
  }

  const chain = () => editor.chain().focus();
  const buttons: ToolButton[] = [
    {
      key: "bold",
      label: "Bold",
      content: <strong>B</strong>,
      pressed: state.bold,
      run: () => chain().toggleBold().run(),
    },
    {
      key: "italic",
      label: "Italic",
      content: <em>I</em>,
      pressed: state.italic,
      run: () => chain().toggleItalic().run(),
    },
    {
      key: "underline",
      label: "Underline",
      content: <u>U</u>,
      pressed: state.underline,
      run: () => chain().toggleUnderline().run(),
    },
    {
      key: "h3",
      label: "H3 heading",
      content: "H3",
      pressed: state.h3,
      run: () => chain().toggleHeading({ level: 3 }).run(),
    },
    {
      key: "h4",
      label: "H4 subheading",
      content: "H4",
      pressed: state.h4,
      run: () => chain().toggleHeading({ level: 4 }).run(),
    },
    {
      key: "bullet",
      label: "Bulleted list",
      content: "Bulleted",
      pressed: state.bullet,
      run: () => chain().toggleBulletList().run(),
    },
    {
      key: "ordered",
      label: "Numbered list",
      content: "Numbered",
      pressed: state.ordered,
      run: () => chain().toggleOrderedList().run(),
    },
    {
      key: "link",
      label: "Link",
      content: "Link",
      pressed: state.link,
      popup: true,
      run: openLink,
    },
    {
      key: "undo",
      label: "Undo",
      content: "Undo",
      disabled: !state.canUndo,
      run: () => chain().undo().run(),
    },
    {
      key: "redo",
      label: "Redo",
      content: "Redo",
      disabled: !state.canRedo,
      run: () => chain().redo().run(),
    },
  ];

  const closeLink = () => {
    setLinkOpen(false);
    editor.commands.focus();
  };

  return (
    <div className="flex flex-col">
      <Toolbar buttons={buttons} controls={props.id} />
      <div
        className={`rounded-b border bg-white ${props.invalid ? "border-danger" : "border-line"} focus-within:outline focus-within:outline-2 focus-within:outline-focus`}
      >
        <EditorContent editor={editor} />
      </div>
      {linkOpen ? (
        <LinkDialog
          open
          initialHref={linkInit.href}
          askText={linkInit.askText}
          onClose={closeLink}
          onRemove={() => {
            editor.chain().focus().extendMarkRange("link").unsetLink().run();
            setLinkOpen(false);
          }}
          onApply={(href, text) => {
            if (linkInit.askText) {
              editor
                .chain()
                .focus()
                .insertContent({ type: "text", text, marks: [{ type: "link", attrs: { href } }] })
                .run();
            } else {
              editor.chain().focus().extendMarkRange("link").setLink({ href }).run();
            }
            setLinkOpen(false);
          }}
        />
      ) : null}
    </div>
  );
}
