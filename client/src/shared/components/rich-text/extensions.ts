import { Extension } from "@tiptap/core";
import { ListItem, ListKeymap } from "@tiptap/extension-list";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import StarterKit from "@tiptap/starter-kit";
import { MAX_HTML } from "./limits";
import { JOB_LINK_PATTERN } from "./sanitize";

/**
 * List items without the Tab shortcuts: Tab and Shift+Tab always move focus (WCAG 2.1.2, no keyboard
 * trap). Ctrl+] and Ctrl+[ indent and outdent instead.
 */
const FocusSafeListItem = ListItem.extend({
  addKeyboardShortcuts() {
    return {
      Enter: () => this.editor.commands.splitListItem(this.name),
      "Mod-]": () => this.editor.commands.sinkListItem(this.name),
      "Mod-[": () => this.editor.commands.liftListItem(this.name),
    };
  },
});

/**
 * StarterKit's list keymap (Backspace and Delete joining lists) without its Tab shortcut, which
 * would move a paragraph after a list into the list (AS-278, no keyboard trap).
 */
const ListKeymapWithoutTab = ListKeymap.extend({
  addKeyboardShortcuts() {
    const { Tab: _tab, ...rest } = this.parent?.() ?? {};
    void _tab;
    return rest;
  },
});

/**
 * A hard stop far past the limits: an edit that grows the document beyond what the server would
 * ever parse (60,000 characters of HTML, and a document position is never more than one character of
 * HTML) is refused, so a huge paste cannot freeze the page. The exact limits are checked, and shown,
 * by the field. Deleting is always allowed.
 */
function sizeGuard(onRefused: () => void) {
  return Extension.create({
    name: "sizeGuard",
    addProseMirrorPlugins() {
      return [
        new Plugin({
          key: new PluginKey("sizeGuard"),
          filterTransaction(tr, state) {
            if (!tr.docChanged) return true;
            const grows = tr.doc.content.size > state.doc.content.size;
            if (grows && tr.doc.content.size > MAX_HTML) {
              onRefused();
              return false;
            }
            return true;
          },
        }),
      ];
    },
  });
}

/** Exactly the editor's feature set: bold, italic, underline, h3, h4, bullet and numbered lists, links. */
export function jobTextExtensions(onRefused: () => void) {
  return [
    StarterKit.configure({
      blockquote: false,
      code: false,
      codeBlock: false,
      horizontalRule: false,
      strike: false,
      dropcursor: false,
      gapcursor: false,
      trailingNode: false,
      listItem: false,
      listKeymap: false,
      heading: { levels: [3, 4] },
      link: {
        openOnClick: false,
        autolink: false,
        linkOnPaste: false,
        defaultProtocol: "https",
        // The same address rule as the sanitiser: applied to what is pasted and what is loaded too.
        isAllowedUri: (url) => JOB_LINK_PATTERN.test(url.trim()),
        // The server stores no rel or target; the page adds them when it renders.
        HTMLAttributes: { rel: null, target: null, class: null },
      },
    }),
    FocusSafeListItem,
    ListKeymapWithoutTab,
    sizeGuard(onRefused),
  ];
}
