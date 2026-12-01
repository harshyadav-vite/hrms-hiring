import { Dialog, InputBase } from "@mui/material";
import { useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router";
import { useRegistry } from "@/app/RegistryContext";
import { useUiStore } from "@/shared/store/ui";
import { paletteEntries, type PaletteEntry } from "./navModel";
import { useShortcut } from "./shortcuts";
import { useViewer } from "./useViewer";

/**
 * Ctrl+K: type to filter every screen and command the user may open, arrows to move, Enter to go,
 * Esc to close. Keyboard only; focus returns to where it was (MUI Dialog restores it).
 */
export function CommandPalette({ entries: provided }: { entries?: PaletteEntry[] }) {
  const open = useUiStore((s) => s.commandPaletteOpen);
  const setOpen = useUiStore((s) => s.setCommandPaletteOpen);
  const navigate = useNavigate();
  const viewer = useViewer();
  const registry = useRegistry();
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();

  useShortcut({
    combo: "mod+k",
    handler: (e) => {
      e.preventDefault();
      setText("");
      setActive(0);
      setOpen(!useUiStore.getState().commandPaletteOpen);
      return true;
    },
  });

  const all = useMemo(
    () => provided ?? paletteEntries(registry, viewer),
    [provided, registry, viewer],
  );
  const needle = text.trim().toLowerCase();
  const shown = needle
    ? all.filter(
        (e) => e.label.toLowerCase().includes(needle) || e.hint.toLowerCase().includes(needle),
      )
    : all;

  const run = (entry: PaletteEntry | undefined) => {
    if (!entry) return;
    setOpen(false);
    if (entry.run) entry.run();
    if (entry.to) navigate(entry.to);
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, shown.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      run(shown[active]);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={() => setOpen(false)}
      fullWidth
      maxWidth="sm"
      aria-label="Command palette"
      slotProps={{
        transition: { onEntered: () => inputRef.current?.focus() },
        paper: { sx: { alignSelf: "flex-start", mt: "12vh" } },
      }}
    >
      <div className="border-b border-line px-3 py-2">
        <InputBase
          id={`${listId}-input`}
          inputRef={inputRef}
          fullWidth
          autoComplete="off"
          placeholder="Go to a screen or run a command…"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
          inputProps={{
            role: "combobox",
            "aria-label": "Type a screen or command",
            "aria-expanded": true,
            "aria-controls": listId,
            "aria-autocomplete": "list",
            ...(shown[active] ? { "aria-activedescendant": `${listId}-${active}` } : {}),
          }}
        />
      </div>
      <div
        id={listId}
        role="listbox"
        aria-label="Screens and commands"
        className="max-h-80 overflow-auto p-1"
      >
        {shown.length === 0 ? (
          <p className="m-0 px-3 py-3 text-ink-3">Nothing matches “{text.trim()}”.</p>
        ) : (
          shown.map((entry, i) => (
            <div
              key={entry.id}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={`flex cursor-pointer items-center justify-between rounded-ui px-3 py-2 ${i === active ? "bg-surface-3" : ""}`}
              onMouseEnter={() => setActive(i)}
              onClick={() => run(entry)}
              onKeyDown={(e) => e.key === "Enter" && run(entry)}
              tabIndex={-1}
            >
              <span className="text-ink-1">{entry.label}</span>
              <span className="text-xs text-ink-3">{entry.hint}</span>
            </div>
          ))
        )}
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        {`${shown.length} ${shown.length === 1 ? "match" : "matches"}`}
      </div>
    </Dialog>
  );
}
