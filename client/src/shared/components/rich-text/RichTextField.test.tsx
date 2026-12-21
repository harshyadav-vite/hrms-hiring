import { zodResolver } from "@hookform/resolvers/zod";
import { ThemeProvider } from "@mui/material/styles";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Editor } from "@tiptap/react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { axeViolations } from "@/test/axe";
import { muiTheme } from "@/theme/muiTheme";
import { MAX_TEXT, richTextProblem } from "./limits";
import { normaliseHtml } from "./sanitize";
import { RichTextField } from "./RichTextField";

// jsdom has no layout: ProseMirror asks for rectangles when it scrolls the cursor into view.
beforeAll(() => {
  const rect = { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 };
  const stub = Object.assign(() => ({ ...rect, toJSON: () => rect }), {});
  Range.prototype.getBoundingClientRect = stub;
  Range.prototype.getClientRects = () =>
    ({
      length: 0,
      item: () => null,
      [Symbol.iterator]: [][Symbol.iterator],
    }) as unknown as DOMRectList;
  Document.prototype.elementFromPoint = () => null;
});

const schema = z.object({
  description: z.string().superRefine((v, ctx) => {
    const p = richTextProblem(v);
    if (p) ctx.addIssue({ code: "custom", message: p });
  }),
});
type Values = z.infer<typeof schema>;

let current: Editor | null = null;
let changes = 0;

function Harness({ initial = "", readOnly = false }: { initial?: string; readOnly?: boolean }) {
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { description: initial },
    mode: "onChange",
  });
  const value = form.watch("description");
  return (
    <ThemeProvider theme={muiTheme}>
      <form noValidate aria-label="Test form">
        <RichTextField<Values>
          control={form.control}
          name="description"
          label="Description"
          required
          hint="Shown on the careers page."
          readOnly={readOnly}
          onEditor={(e) => {
            current = e;
            if (e) e.on("update", () => (changes += 1));
          }}
        />
        <button type="button">After</button>
        <button type="button" onClick={() => form.setValue("description", "<p>from outside</p>")}>
          Set from outside
        </button>
        <output data-testid="value">{value}</output>
      </form>
    </ThemeProvider>
  );
}

const editorBox = () => screen.findByRole("textbox", { name: /^Description/ });
const valueOf = () => screen.getByTestId("value").textContent ?? "";

async function open(initial = "") {
  render(<Harness initial={initial} />);
  await editorBox();
  await waitFor(() => expect(current).not.toBeNull());
  return current as Editor;
}

beforeEach(() => {
  current = null;
  changes = 0;
});

describe("RichTextField", () => {
  it("loads the editor lazily, labelled, with a labelled toolbar of exactly the allowed tools", async () => {
    render(<Harness />);
    const box = await editorBox();
    expect(box).toHaveAttribute("aria-multiline", "true");
    expect(box).toHaveAttribute("aria-required", "true");
    const toolbar = screen.getByRole("toolbar", { name: "Text formatting" });
    const names = within(toolbar)
      .getAllByRole("button")
      .map((b) => b.getAttribute("aria-label"));
    expect(names).toEqual([
      "Bold",
      "Italic",
      "Underline",
      "H3 heading",
      "H4 subheading",
      "Bulleted list",
      "Numbered list",
      "Link",
      "Undo",
      "Redo",
    ]);
  });

  it("does not report a change, and the stored value stays, when a post is only opened", async () => {
    const stored =
      "<h3>About</h3><ul><li>One</li><li><p>Two</p></li></ul><p>Hi <strong>there</strong></p>";
    await open(stored);
    expect(changes).toBe(0);
    expect(valueOf()).toBe(stored);
  });

  it("an edit that is undone compares equal to the stored value", async () => {
    const stored = "<ul><li>One</li></ul>";
    const editor = await open(stored);
    act(() => {
      editor.commands.setTextSelection(editor.state.doc.content.size - 2);
      editor.commands.insertContent("x");
    });
    await waitFor(() => expect(valueOf()).not.toBe(stored));
    act(() => {
      editor.commands.undo();
    });
    await waitFor(() => expect(normaliseHtml(valueOf())).toBe(normaliseHtml(stored)));
  });

  it("the toolbar applies bold, italic, underline, headings and lists", async () => {
    const user = userEvent.setup();
    const editor = await open("<p>word</p>");
    act(() => {
      editor.commands.selectAll();
    });
    const press = async (name: string) => user.click(screen.getByRole("button", { name }));
    await press("Bold");
    expect(screen.getByRole("button", { name: "Bold" })).toHaveAttribute("aria-pressed", "true");
    await press("Italic");
    await press("Underline");
    expect(valueOf()).toBe("<p><strong><em><u>word</u></em></strong></p>");
    await press("H3 heading");
    expect(valueOf()).toMatch(/^<h3>/);
    await press("H4 subheading");
    expect(valueOf()).toMatch(/^<h4>/);
    expect(screen.getByRole("button", { name: "H4 subheading" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await press("Bulleted list");
    expect(valueOf()).toMatch(/^<ul><li>/);
    await press("Bulleted list");
    await press("Numbered list");
    expect(valueOf()).toMatch(/^<ol><li>/);
  });

  it("keyboard shortcuts work in the text", async () => {
    const user = userEvent.setup();
    const editor = await open("<p>word</p>");
    act(() => {
      editor.commands.selectAll();
    });
    (await editorBox()).focus();
    await user.keyboard("{Control>}b{/Control}");
    expect(valueOf()).toBe("<p><strong>word</strong></p>");
    await user.keyboard("{Control>}i{/Control}");
    expect(valueOf()).toMatch(/^<p>(<strong><em>|<em><strong>)word/);
    await user.keyboard("{Control>}u{/Control}");
    expect(valueOf()).toContain("<u>");
  });

  it("the toolbar is one tab stop with arrow-key movement", async () => {
    const user = userEvent.setup();
    await open("<p>x</p>");
    const toolbar = screen.getByRole("toolbar");
    const buttons = within(toolbar).getAllByRole("button");
    expect(buttons.filter((b) => b.tabIndex === 0)).toHaveLength(1);
    await user.tab();
    expect(buttons[0]).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(buttons[1]).toHaveFocus();
    await user.keyboard("{End}");
    // Redo is disabled while there is nothing to redo, so End lands on the last enabled button.
    expect(within(toolbar).getByRole("button", { name: "Link" })).toHaveFocus();
    await user.keyboard("{Home}");
    expect(buttons[0]).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(within(toolbar).getByRole("button", { name: "Link" })).toHaveFocus();
    await user.tab();
    expect(await editorBox()).toHaveFocus(); // one Tab leaves the toolbar for the text
  });

  it("Tab moves focus out of the editor, also inside a list (no keyboard trap)", async () => {
    const user = userEvent.setup();
    const editor = await open("<ul><li>one</li><li>two</li></ul>");
    act(() => {
      editor.commands.setTextSelection(editor.state.doc.content.size - 3);
    });
    (await editorBox()).focus();
    await user.tab();
    expect(screen.getByRole("button", { name: "After" })).toHaveFocus();
    expect(valueOf()).toBe("<ul><li>one</li><li>two</li></ul>");
  });

  it("Tab in a paragraph after a list does not pull it into the list (AS-278)", async () => {
    const user = userEvent.setup();
    const editor = await open("<ul><li>one</li></ul><p>after</p>");
    let start = 0;
    editor.state.doc.descendants((node, pos) => {
      if (node.type.name === "paragraph" && node.textContent === "after") start = pos + 1;
    });
    act(() => {
      editor.commands.setTextSelection(start);
    });
    (await editorBox()).focus();
    await user.tab();
    expect(screen.getByRole("button", { name: "After" })).toHaveFocus();
    expect(editor.getHTML()).toBe("<ul><li><p>one</p></li></ul><p>after</p>");
    await user.tab({ shift: true });
    expect(editor.getHTML()).toBe("<ul><li><p>one</p></li></ul><p>after</p>");
  });

  it("the link dialog refuses javascript: and unsafe addresses and says why", async () => {
    const user = userEvent.setup();
    const editor = await open("<p>go here</p>");
    act(() => {
      editor.commands.selectAll();
    });
    await user.click(screen.getByRole("button", { name: "Link" }));
    const dialog = await screen.findByRole("dialog", { name: "Add link" });
    const input = within(dialog).getByLabelText("Web address or email");
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "JaVaScRiPt:alert(1)"]) {
      await user.clear(input);
      await user.type(input, bad);
      await user.click(within(dialog).getByRole("button", { name: "Add link" }));
      expect(await within(dialog).findByText(/Only web addresses/)).toBeVisible();
      expect(valueOf()).toBe("<p>go here</p>");
    }
    await user.clear(input);
    await user.type(input, "example.com/jobs");
    await user.click(within(dialog).getByRole("button", { name: "Add link" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(valueOf()).toBe('<p><a href="https://example.com/jobs">go here</a></p>');
  });

  it("Ctrl+K opens the link dialog, and an existing link can be removed", async () => {
    const user = userEvent.setup();
    const editor = await open('<p><a href="https://a.test">site</a></p>');
    act(() => {
      editor.commands.setTextSelection(3);
    });
    (await editorBox()).focus();
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Edit link" });
    expect(within(dialog).getByLabelText("Web address or email")).toHaveValue("https://a.test");
    await user.click(within(dialog).getByRole("button", { name: "Remove link" }));
    await waitFor(() => expect(valueOf()).toBe("<p>site</p>"));
  });

  it("with nothing selected the dialog asks for the link text", async () => {
    const user = userEvent.setup();
    await open("");
    await user.click(screen.getByRole("button", { name: "Link" }));
    const dialog = await screen.findByRole("dialog", { name: "Add link" });
    await user.type(within(dialog).getByLabelText("Text to show"), "Mail us");
    await user.type(within(dialog).getByLabelText("Web address or email"), "hr@example.com");
    await user.click(within(dialog).getByRole("button", { name: "Add link" }));
    await waitFor(() => expect(valueOf()).toContain('<a href="mailto:hr@example.com">Mail us</a>'));
  });

  it("pasted or loaded content outside the allow-list never becomes part of the document", async () => {
    const editor = await open("");
    act(() => {
      editor.commands.insertContent(
        "<h1>Big</h1><h2>Two</h2><script>alert(1)</script><img src=x onerror=alert(1)><table><tr><td>cell</td></tr></table>" +
          '<blockquote>q</blockquote><p style="color:red" class="x"><a href="javascript:alert(1)">bad</a> <a href="/rel">rel</a> <s>strike</s> <code>c</code></p>',
      );
    });
    await waitFor(() => expect(valueOf()).not.toBe(""));
    const html = valueOf();
    expect(html).not.toMatch(
      /<(script|img|table|blockquote|h1|h2|s|code)\b|style=|class=|onerror|javascript:|href="\/rel/i,
    );
    expect(html).toContain("bad");
    expect(html).toContain("cell");
  });

  it("shows the visible character count, not the markup length", async () => {
    await open("<p><strong>abc</strong></p>");
    expect(screen.getByText(`3 of ${MAX_TEXT.toLocaleString("en-IN")} characters`)).toBeVisible();
  });

  it("warns before the server would refuse: over 20,000 characters", async () => {
    const editor = await open("");
    act(() => {
      editor.commands.setContent(`<p>${"a".repeat(MAX_TEXT + 5)}</p>`, { emitUpdate: true });
    });
    const box = await editorBox();
    await waitFor(() => expect(box).toHaveAttribute("aria-invalid", "true"));
    expect(screen.getByText("Keep this under 20,000 characters.")).toBeVisible();
    expect(box.getAttribute("aria-describedby")).toContain(
      screen.getByText("Keep this under 20,000 characters.").id,
    );
  });

  it("warns about too many lists", async () => {
    const editor = await open("");
    act(() => {
      editor.commands.setContent("<ul><li>a</li></ul><p>x</p>".repeat(101), { emitUpdate: true });
    });
    expect(
      await screen.findByText("This text has too much formatting; simplify it."),
    ).toBeVisible();
  });

  it("an edit that would make the document far too large is refused", async () => {
    const editor = await open("");
    act(() => {
      editor.commands.insertContent(`<p>${"a".repeat(70_000)}</p>`);
    });
    expect(editor.getText().length).toBeLessThan(1000);
    expect(await screen.findByText(/That edit was refused/)).toBeInTheDocument();
  });

  it("adopts a value set from outside the editor", async () => {
    const editor = await open("<p>old</p>");
    act(() => {
      editor.commands.setContent("<p>new</p>", { emitUpdate: false });
    });
    expect(editor.getHTML()).toBe("<p>new</p>");
  });

  it("survives an editor that was destroyed before its effects ran (BUG-U59-03)", async () => {
    // useEditor destroys an editor on a 1 ms timer that its effect must cancel; on a slow commit the
    // effect still holds the destroyed instance, and getHTML() threw "reading 'cached'" on null.
    const user = userEvent.setup();
    const editor = await open("<p>old</p>");
    act(() => editor.destroy());
    await user.click(screen.getByRole("button", { name: "Set from outside" }));
    expect(screen.getByRole("form", { name: "Test form" })).toBeInTheDocument();
    expect(valueOf()).toBe("<p>from outside</p>");
  });

  it("read-only shows the text as candidates see it, without the editor", async () => {
    render(
      <Harness
        initial={'<h3>T</h3><p>x <a href="https://a.test">link</a></p><script>alert(1)</script>'}
        readOnly
      />,
    );
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("toolbar")).toBeNull();
    const group = screen.getByRole("group", { name: /^Description/ });
    expect(within(group).getByRole("heading", { level: 3 })).toHaveTextContent("T");
    const link = within(group).getByRole("link", { name: "link" });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(group.innerHTML).not.toContain("<script");
  });

  it("has no serious or critical accessibility violations (editor, count, error)", async () => {
    const { container } = render(<Harness initial="<h3>Title</h3><p>Some text</p>" />);
    await editorBox();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("has no accessibility violations with the link dialog open", async () => {
    const user = userEvent.setup();
    await open("<p>x</p>");
    await user.click(screen.getByRole("button", { name: "Link" }));
    const dialog = await screen.findByRole("dialog");
    expect(await axeViolations(dialog)).toEqual([]);
  });
});
