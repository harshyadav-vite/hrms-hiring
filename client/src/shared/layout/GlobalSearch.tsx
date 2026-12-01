import { CircularProgress, ClickAwayListener, InputBase, Paper } from "@mui/material";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router";
import { MIN_SEARCH_LENGTH, useGlobalSearch, type SearchResult } from "@/api/hooks/search";
import { safeNextPath } from "@/shared/auth/guards";
import { useCurrentCompany } from "@/shared/auth/permissions";
import { Icon } from "@/shared/components/feedback/Icon";
import { useShortcut } from "./shortcuts";

const DEBOUNCE_MS = 300;
const KIND_LABEL: Record<SearchResult["kind"], string> = { application: "Applicant", job: "Job" };

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

/**
 * Header search (M01): debounced, results in a keyboard-navigable list, Enter opens the highlighted
 * (else first) result. `/` focuses it from anywhere that is not a text field.
 */
export function GlobalSearch() {
  const company = useCurrentCompany();
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const term = useDebounced(text, DEBOUNCE_MS);
  const listId = useId();
  const query = useGlobalSearch(company?.slug ?? null, term);

  useShortcut({
    combo: "/",
    priority: -10, // any screen that wants "/" for its own grid search wins
    handler: (e) => {
      e.preventDefault();
      inputRef.current?.focus();
      inputRef.current?.select();
      return true;
    },
  });

  if (!company) return null;

  const results = query.data ?? [];
  const searching = text.trim().length >= MIN_SEARCH_LENGTH;
  const settled = searching && term === text && !query.isFetching;
  const showPanel = open && searching;
  const activeId = active >= 0 && results[active] ? `${listId}-opt-${active}` : undefined;

  const openResult = (r: SearchResult | undefined) => {
    const to = safeNextPath(r?.to);
    if (!r || !to) return;
    setOpen(false);
    setText("");
    setActive(-1);
    navigate(to);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActive((i) => (results.length === 0 ? -1 : Math.min(i + 1, results.length - 1)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, -1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      openResult(results[active] ?? results[0]);
    } else if (e.key === "Escape") {
      if (open || text) {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        if (!open) setText("");
      }
    }
  };

  return (
    <ClickAwayListener onClickAway={() => setOpen(false)}>
      <div role="search" className="relative w-full">
        <div className="flex h-8 items-center gap-2 rounded-ui border border-line-strong bg-surface px-2 focus-within:border-2 focus-within:border-focus">
          <Icon name="Search" decorative size={16} className="text-ink-3" />
          <InputBase
            id={`${listId}-input`}
            inputRef={inputRef}
            value={text}
            placeholder="Search applicants, jobs…  ( / )"
            autoComplete="off"
            fullWidth
            sx={{ minHeight: 0, "& input": { padding: 0 } }}
            onChange={(e) => {
              setText(e.target.value);
              setOpen(true);
              setActive(-1);
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={onKeyDown}
            inputProps={{
              role: "combobox",
              "aria-label": "Search applicants and jobs",
              "aria-expanded": showPanel,
              "aria-controls": listId,
              "aria-autocomplete": "list",
              ...(activeId ? { "aria-activedescendant": activeId } : {}),
            }}
          />
          {searching && query.isFetching ? <CircularProgress size={14} aria-hidden="true" /> : null}
        </div>
        <div role="status" aria-live="polite" className="sr-only">
          {settled ? `${results.length} ${results.length === 1 ? "result" : "results"}` : ""}
        </div>
        {showPanel ? (
          <Paper
            elevation={4}
            className="absolute left-0 right-0 top-9 z-50 max-h-96 overflow-auto"
            sx={{ border: "1px solid var(--line)" }}
          >
            {query.isError ? (
              <p className="p-3 text-danger">Search is unavailable. Try again in a moment.</p>
            ) : results.length === 0 ? (
              <p className="p-3 text-ink-3">
                {settled ? `No results for “${term.trim()}”.` : "Searching…"}
              </p>
            ) : null}
            <div id={listId} role="listbox" aria-label="Search results" className="">
              {results.map((r, i) => (
                <div
                  key={`${r.kind}:${r.id}`}
                  id={`${listId}-opt-${i}`}
                  role="option"
                  aria-selected={i === active}
                  className={`flex cursor-pointer items-baseline gap-2 px-3 py-2 ${i === active ? "bg-surface-3" : "hover:bg-surface-2"}`}
                  onMouseEnter={() => setActive(i)}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => openResult(r)}
                  onKeyDown={(e) => e.key === "Enter" && openResult(r)}
                  tabIndex={-1}
                >
                  <span className="rounded-ui bg-surface-3 px-1.5 text-xs font-semibold text-ink-2">
                    {KIND_LABEL[r.kind]}
                  </span>
                  <span className="font-medium text-ink-1">{r.title}</span>
                  <span className="truncate text-ink-3">{r.subtitle}</span>
                </div>
              ))}
            </div>
          </Paper>
        ) : null}
      </div>
    </ClickAwayListener>
  );
}
