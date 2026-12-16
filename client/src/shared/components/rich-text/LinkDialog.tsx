import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
} from "@mui/material";
import { useId, useState } from "react";
import { linkAddress } from "./link";

export interface LinkDialogProps {
  open: boolean;
  /** The address of the link the cursor is in, or "" for a new link. */
  initialHref: string;
  /** True when nothing is selected and no link is under the cursor: the dialog also asks for the text. */
  askText: boolean;
  onApply(href: string, text: string): void;
  onRemove(): void;
  onClose(): void;
}

/** Add, change or remove a link. Only http, https and mailto addresses are accepted. */
export function LinkDialog(props: LinkDialogProps) {
  const titleId = useId();
  const [href, setHref] = useState(props.initialHref);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [textError, setTextError] = useState<string | null>(null);

  const submit = () => {
    const result = linkAddress(href);
    if (result.error !== undefined) {
      setError(result.error);
      return;
    }
    if (props.askText && text.trim() === "") {
      setTextError("Enter the text to show.");
      return;
    }
    props.onApply(result.href, text.trim());
  };

  return (
    <Dialog
      open={props.open}
      onClose={props.onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
    >
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          e.stopPropagation(); // the dialog sits inside the job form
          submit();
        }}
      >
        <DialogTitle id={titleId}>{props.initialHref ? "Edit link" : "Add link"}</DialogTitle>
        <DialogContent className="flex flex-col gap-3">
          {props.askText ? (
            <TextField
              label="Text to show"
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setTextError(null);
              }}
              error={textError !== null}
              helperText={textError ?? "Nothing is selected, so this text is added."}
              size="small"
              margin="dense"
              fullWidth
              autoFocus
            />
          ) : null}
          <TextField
            label="Web address or email"
            value={href}
            onChange={(e) => {
              setHref(e.target.value);
              setError(null);
            }}
            error={error !== null}
            helperText={error ?? "For example https://example.com or hr@example.com"}
            size="small"
            margin="dense"
            fullWidth
            autoFocus={!props.askText}
            slotProps={{ htmlInput: { inputMode: "url", autoComplete: "off" } }}
          />
        </DialogContent>
        <DialogActions>
          {props.initialHref ? (
            <Button color="error" onClick={props.onRemove} sx={{ marginRight: "auto" }}>
              Remove link
            </Button>
          ) : null}
          <Button onClick={props.onClose}>Cancel</Button>
          <Button type="submit" variant="contained">
            {props.initialHref ? "Save link" : "Add link"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
