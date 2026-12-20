import { Alert } from "@mui/material";
import { useEffect } from "react";
import { useFormContext, useWatch } from "react-hook-form";
import { useAvailability, type AvailabilityEntry } from "@/api/hooks/adminCompanies";
import { TextField } from "@/shared/components/fields";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { slugify, type WizardValues } from "./model";

function Availability({
  entry: answer,
  expected,
  checking,
  what,
}: {
  entry: AvailabilityEntry | undefined;
  /** What the field holds now, normalised like the server does. */
  expected: string;
  checking: boolean;
  what: string;
}) {
  // An answer about an earlier value (a slow reply that arrives after more typing) is ignored.
  const entry = answer && answer.value === expected ? answer : undefined;
  let text = "";
  if (checking) text = `Checking the ${what}…`;
  else if (entry?.available) text = `This ${what} is free.`;
  else if (entry?.message) text = entry.message;
  return (
    <p
      role="status"
      aria-live="polite"
      className={`m-0 min-h-5 text-xs ${entry && !entry.available && !checking ? "text-danger" : "text-ink-2"}`}
    >
      {text}
    </p>
  );
}

/** Step 1: names, short code, web address (suggested from the name), address, declaration. */
export function DetailsStep() {
  const form = useFormContext<WizardValues>();
  const { control, setValue, getFieldState, formState } = form;
  const name = useWatch({ control, name: "name" });
  const slug = useWatch({ control, name: "slug" });
  const code = useWatch({ control, name: "code" });
  // Suggest the web address from the name until the admin types one themselves.
  useEffect(() => {
    if (!getFieldState("slug", formState).isDirty) {
      setValue("slug", slugify(name), { shouldValidate: formState.isSubmitted });
    }
  }, [name, setValue, getFieldState, formState]);

  const dSlug = useDebounce(slug.trim().toLowerCase(), 400);
  const dCode = useDebounce(code.trim().toUpperCase(), 400);
  const settled = dSlug === slug.trim().toLowerCase() && dCode === code.trim().toUpperCase();
  const query = useAvailability(dSlug, dCode, dSlug !== "" || dCode !== "");
  const checking = !settled || query.isFetching;
  const origin = typeof window === "undefined" ? "" : window.location.origin;

  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField<WizardValues>
          name="name"
          label="Display name"
          required
          maxLength={200}
          autoComplete="off"
        />
        <TextField<WizardValues>
          name="legalName"
          label="Legal name"
          maxLength={300}
          autoComplete="off"
          hint="As registered, for letters and offers."
        />
        <div className="flex flex-col gap-1">
          <TextField<WizardValues>
            name="code"
            label="Short code"
            required
            maxLength={16}
            autoComplete="off"
            hint="2 to 16 letters or digits. Used in application, requisition and offer numbers."
          />
          <Availability
            entry={query.data?.code}
            expected={dCode}
            checking={checking && code.trim() !== ""}
            what="short code"
          />
        </div>
        <div className="flex flex-col gap-1">
          <TextField<WizardValues>
            name="slug"
            label="Web address"
            required
            maxLength={49}
            autoComplete="off"
            hint={`Careers link: ${origin}/careers/${slug || "<web-address>"}/jobs/…`}
          />
          <Availability
            entry={query.data?.slug}
            expected={dSlug}
            checking={checking && slug.trim() !== ""}
            what="web address"
          />
        </div>
      </div>
      <Alert severity="warning" icon={false} role="note">
        <strong>The web address cannot be changed later.</strong> It is part of every page link and
        every public careers link, so check it now.
      </Alert>
      <TextField<WizardValues>
        name="address"
        label="Registered address"
        multiline
        rows={2}
        maxLength={1000}
        autoComplete="off"
      />
      <TextField<WizardValues>
        name="declarationText"
        label="Candidate declaration"
        required
        multiline
        rows={3}
        maxLength={1000}
        hint="The sentence candidates tick when they apply. Pre-filled with the standard text."
      />
    </div>
  );
}
