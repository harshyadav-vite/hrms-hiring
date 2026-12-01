import { useEffect, useRef, useState } from "react";
import type { Parsed } from "./parsers";

/**
 * A field whose control is free text but whose form value is something else (an ISO date, "HH:mm", a
 * number). Keeps what the person typed, emits the parsed value as soon as it is valid (empty string/null
 * while it is not), and reformats the text on blur. A bad entry shows `invalidMessage` after blur.
 */
export function useTextBacked<V>(opts: {
  value: V;
  emit: (value: V) => void;
  onBlur: () => void;
  format: (value: V) => string;
  parse: (text: string) => Parsed<V>;
  empty: V;
  invalidMessage: string;
}) {
  const { value, emit, onBlur, format, parse, empty, invalidMessage } = opts;
  const [text, setText] = useState(() => format(value));
  const [localError, setLocalError] = useState<string | null>(null);
  const lastEmitted = useRef<V>(value);

  // A reset or setValue from outside replaces what is shown.
  useEffect(() => {
    if (!Object.is(value, lastEmitted.current)) {
      lastEmitted.current = value;
      setText(format(value));
      setLocalError(null);
    }
  }, [value, format]);

  const push = (next: V) => {
    lastEmitted.current = next;
    emit(next);
  };

  return {
    text,
    localError,
    onTextChange(next: string) {
      setText(next);
      const parsed = parse(next);
      if (parsed.kind === "ok") {
        push(parsed.value);
        setLocalError(null);
      } else {
        push(empty);
        if (parsed.kind === "empty") setLocalError(null);
      }
    },
    onTextBlur() {
      const parsed = parse(text);
      if (parsed.kind === "ok") {
        setText(format(parsed.value));
        setLocalError(null);
      } else if (parsed.kind === "invalid") {
        setLocalError(invalidMessage);
      }
      onBlur();
    },
    /** Set from a picker. */
    setValue(next: V) {
      push(next);
      setText(format(next));
      setLocalError(null);
    },
  };
}
