import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  FormHelperText,
  FormLabel,
  OutlinedInput,
  Radio,
  RadioGroup,
} from "@mui/material";
import {
  createContext,
  useCallback,
  useContext,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

export interface ConfirmOptions {
  title: string;
  body: ReactNode;
  confirmLabel: string;
  tone?: "primary" | "danger";
  /**
   * Ask for a reason. With `choices` the user picks one (returned as `choice`); without, they type text
   * (returned as `reason`, at least `minLength` characters when given).
   */
  reason?: {
    label: string;
    required: boolean;
    minLength?: number;
    choices?: { value: string; label: string }[];
  };
  /** The user must type this exactly before the action is allowed (names the object, e.g. a job title). */
  typeToConfirm?: string;
}

export type ConfirmResult = false | { reason?: string; choice?: string };
export type ConfirmFn = (options: ConfirmOptions) => Promise<ConfirmResult>;

const ConfirmContext = createContext<ConfirmFn | null>(null);

/**
 * `const confirm = useConfirm(); const ok = await confirm({ title, body, confirmLabel, tone: "danger" })`.
 * Resolves `false` on cancel, Esc or backdrop click; otherwise `{ reason?, choice? }`. Ctrl+Enter confirms.
 * The dialog traps focus and returns it to the button that opened it (MUI Modal).
 */
export function useConfirm(): ConfirmFn {
  const fn = useContext(ConfirmContext);
  if (!fn) throw new Error("useConfirm() needs <ConfirmProvider> above it");
  return fn;
}

interface Pending {
  options: ConfirmOptions;
  resolve: (result: ConfirmResult) => void;
}

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState<Pending | null>(null);
  const current = useRef<Pending | null>(null);

  const confirm = useCallback<ConfirmFn>((options) => {
    // Opening a second confirmation while one is showing cancels the first.
    current.current?.resolve(false);
    return new Promise<ConfirmResult>((resolve) => {
      const next = { options, resolve };
      current.current = next;
      setPending(next);
    });
  }, []);

  const finish = (result: ConfirmResult) => {
    const p = current.current;
    current.current = null;
    setPending(null);
    p?.resolve(result);
  };

  const value = useMemo(() => confirm, [confirm]);
  return (
    <ConfirmContext.Provider value={value}>
      {children}
      {pending ? (
        <ConfirmDialog key={pending.options.title} options={pending.options} onFinish={finish} />
      ) : null}
    </ConfirmContext.Provider>
  );
}

function ConfirmDialog({
  options,
  onFinish,
}: {
  options: ConfirmOptions;
  onFinish: (r: ConfirmResult) => void;
}) {
  const id = useId();
  const { reason, typeToConfirm } = options;
  const [text, setText] = useState("");
  const [choice, setChoice] = useState("");
  const [typed, setTyped] = useState("");
  const [attempted, setAttempted] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const typeRef = useRef<HTMLInputElement>(null);
  const choiceRef = useRef<HTMLInputElement>(null);
  const danger = options.tone === "danger";

  const reasonError = (() => {
    if (!reason) return null;
    if (reason.choices) return reason.required && choice === "" ? "Choose one" : null;
    const trimmed = text.trim();
    if (reason.required && trimmed === "") return "Enter a reason";
    if (
      reason.minLength &&
      (reason.required || trimmed.length > 0) &&
      trimmed.length < reason.minLength
    ) {
      return `Use at least ${reason.minLength} characters`;
    }
    return null;
  })();
  const typeError =
    typeToConfirm !== undefined && typed.trim() !== typeToConfirm
      ? `Type ${typeToConfirm} exactly`
      : null;

  const submit = () => {
    if (reasonError || typeError) {
      setAttempted(true);
      // first problem gets focus
      (reasonError
        ? reason?.choices
          ? choiceRef.current
          : reasonRef.current
        : typeRef.current
      )?.focus();
      return;
    }
    const result: { reason?: string; choice?: string } = {};
    if (reason?.choices) result.choice = choice;
    else if (reason) result.reason = text.trim();
    onFinish(result);
  };

  const focusStart = () => {
    const target = reason?.choices
      ? choiceRef.current
      : reason
        ? reasonRef.current
        : typeToConfirm !== undefined
          ? typeRef.current
          : danger
            ? cancelRef.current
            : confirmRef.current;
    target?.focus();
  };

  return (
    <Dialog
      open
      onClose={() => onFinish(false)}
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      role="alertdialog"
      fullWidth
      maxWidth="xs"
      onKeyDown={onCtrlEnter(submit)}
      slotProps={{ transition: { onEntered: focusStart } }}
    >
      <DialogTitle id={`${id}-title`}>{options.title}</DialogTitle>
      <DialogContent>
        <div id={`${id}-body`} className="text-ink-2">
          {options.body}
        </div>
        {reason?.choices ? (
          <div className="mt-3">
            <FormLabel id={`${id}-choice`} error={attempted && Boolean(reasonError)}>
              {reason.label}
              {reason.required ? <span className="sr-only"> (required)</span> : null}
            </FormLabel>
            <RadioGroup
              aria-labelledby={`${id}-choice`}
              value={choice}
              onChange={(_, v) => setChoice(v)}
            >
              {reason.choices.map((c, i) => (
                <FormControlLabel
                  key={c.value}
                  value={c.value}
                  label={c.label}
                  control={<Radio slotProps={i === 0 ? { input: { ref: choiceRef } } : {}} />}
                />
              ))}
            </RadioGroup>
            {attempted && reasonError ? (
              <FormHelperText error role="alert">
                {reasonError}
              </FormHelperText>
            ) : null}
          </div>
        ) : reason ? (
          <div className="mt-3 flex flex-col gap-1">
            <FormLabel
              htmlFor={`${id}-reason`}
              component="label"
              error={attempted && Boolean(reasonError)}
            >
              {reason.label}
              {reason.required ? <span className="sr-only"> (required)</span> : null}
            </FormLabel>
            <OutlinedInput
              id={`${id}-reason`}
              multiline
              minRows={3}
              fullWidth
              value={text}
              onChange={(e) => setText(e.target.value)}
              error={attempted && Boolean(reasonError)}
              inputRef={reasonRef}
              inputProps={{
                "aria-invalid": attempted && Boolean(reasonError),
                "aria-describedby": attempted && reasonError ? `${id}-reason-err` : undefined,
                "aria-required": reason.required || undefined,
              }}
            />
            {attempted && reasonError ? (
              <FormHelperText id={`${id}-reason-err`} error>
                {reasonError}
              </FormHelperText>
            ) : null}
          </div>
        ) : null}
        {typeToConfirm !== undefined ? (
          <div className="mt-3 flex flex-col gap-1">
            <FormLabel
              htmlFor={`${id}-type`}
              component="label"
              error={attempted && Boolean(typeError)}
            >
              Type <strong>{typeToConfirm}</strong> to confirm
            </FormLabel>
            <OutlinedInput
              id={`${id}-type`}
              fullWidth
              value={typed}
              autoComplete="off"
              onChange={(e) => setTyped(e.target.value)}
              error={attempted && Boolean(typeError)}
              inputRef={typeRef}
              inputProps={{
                "aria-invalid": attempted && Boolean(typeError),
                "aria-describedby": attempted && typeError ? `${id}-type-err` : undefined,
              }}
            />
            {attempted && typeError ? (
              <FormHelperText id={`${id}-type-err`} error>
                {typeError}
              </FormHelperText>
            ) : null}
          </div>
        ) : null}
      </DialogContent>
      <DialogActions>
        <Button ref={cancelRef} onClick={() => onFinish(false)} color="primary" variant="outlined">
          Cancel
        </Button>
        <Button
          ref={confirmRef}
          onClick={submit}
          variant="contained"
          color={danger ? "error" : "primary"}
        >
          {options.confirmLabel}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
