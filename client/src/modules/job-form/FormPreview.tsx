import { ToggleButton, ToggleButtonGroup } from "@mui/material";
import { useMemo, useState } from "react";
import { FormRenderer } from "@/form-engine";
import type { AnswerMap, FormSchema } from "@/form-engine/schema";

// The candidate's view of a form (application, "preview" mode) or of the document list (checklist mode,
// every item "Waiting"), on a phone-width or a desktop-width page. Nothing typed here is kept or sent.

type Device = "desktop" | "mobile";

export function FormPreview({
  schema,
  kind,
  label,
}: {
  schema: FormSchema;
  kind: "application" | "checklist";
  label: string;
}) {
  const [device, setDevice] = useState<Device>("desktop");
  const [value, setValue] = useState<AnswerMap>({});
  const status = useMemo(() => {
    if (kind !== "checklist") return undefined;
    const out: Record<string, { state: "waiting" }> = {};
    for (const s of schema.sections) for (const q of s.items) out[q.id] = { state: "waiting" };
    return out;
  }, [kind, schema]);

  return (
    <section aria-label={label} className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="m-0 text-base font-semibold text-ink-1">{label}</h3>
        <ToggleButtonGroup
          size="small"
          exclusive
          value={device}
          onChange={(_e, next: Device | null) => {
            if (next) setDevice(next);
          }}
          aria-label="Preview width"
        >
          <ToggleButton value="desktop" aria-label="Desktop width">
            Desktop
          </ToggleButton>
          <ToggleButton value="mobile" aria-label="Mobile width">
            Mobile
          </ToggleButton>
        </ToggleButtonGroup>
      </div>
      <div
        data-testid="preview-frame"
        data-device={device}
        className="mx-auto w-full overflow-auto rounded-ui border border-line bg-surface p-3"
        style={{ maxWidth: device === "mobile" ? 390 : 720 }}
      >
        <FormRenderer
          schema={schema}
          mode={kind === "checklist" ? "checklist" : "preview"}
          value={value}
          onChange={setValue}
          {...(status ? { itemStatus: status, disabled: true } : {})}
        />
      </div>
    </section>
  );
}
