import { Alert, Button } from "@mui/material";
import { useEffect, useRef } from "react";
import { useFormContext, useWatch } from "react-hook-form";
import type { AdminCompany } from "@/api/hooks/adminCompanies";
import { ColourField, SelectField, TextField } from "@/shared/components/fields";
import { DEFAULT_LOOK, originsFromDomains, type WizardValues } from "./model";

interface Props {
  companies: AdminCompany[];
  loading: boolean;
  /** The company the admin is working in: the default branding source (decision 5). */
  currentSlug: string | null;
}

/** Step 2: allowed email domains, browser origins, and branding (copied from a company, editable). */
export function EmailStep({ companies, loading, currentSlug }: Props) {
  const { control, setValue, getFieldState, formState } = useFormContext<WizardValues>();
  const domains = useWatch({ control, name: "domains" });
  const source = useWatch({ control, name: "brandingSource" });

  // Suggest origins from the domains until the admin edits the origins themselves.
  useEffect(() => {
    if (!getFieldState("origins", formState).isDirty) {
      setValue("origins", originsFromDomains(domains));
    }
  }, [domains, setValue, getFieldState, formState]);

  // Default source: the current company, once the list has loaded and the admin has not chosen.
  const defaulted = useRef(false);
  useEffect(() => {
    if (defaulted.current || loading) return;
    defaulted.current = true;
    if (getFieldState("brandingSource", formState).isDirty) return;
    const match = companies.find((c) => c.slug === currentSlug);
    if (match) {
      setValue("brandingSource", match.slug);
      setValue("primary", match.brandTokens.primary ?? DEFAULT_LOOK.primary);
      setValue("accent", match.brandTokens.accent ?? DEFAULT_LOOK.accent);
    }
  }, [loading, companies, currentSlug, setValue, getFieldState, formState]);

  const lastSource = useRef<string | null>(null);
  useEffect(() => {
    // Choosing another source resets the two colours to that company's look.
    if (lastSource.current === null) {
      lastSource.current = source;
      return;
    }
    if (lastSource.current === source) return;
    lastSource.current = source;
    const match = companies.find((c) => c.slug === source);
    setValue("primary", match?.brandTokens.primary ?? DEFAULT_LOOK.primary, {
      shouldValidate: true,
    });
    setValue("accent", match?.brandTokens.accent ?? DEFAULT_LOOK.accent, { shouldValidate: true });
  }, [source, companies, setValue]);

  const sourceOptions = [
    { value: "", label: "Default look (navy and orange)" },
    ...companies.map((c) => ({
      value: c.slug,
      label: `${c.code} · ${c.name}${c.status === "inactive" ? " (inactive)" : ""}`,
    })),
  ];

  return (
    <div className="flex flex-col gap-4">
      <fieldset className="m-0 flex flex-col gap-3 border-0 p-0">
        <legend className="mb-1 p-0 text-sm font-semibold text-ink-1">Email and website</legend>
        <TextField<WizardValues>
          name="domains"
          label="Allowed email domains"
          multiline
          rows={2}
          autoComplete="off"
          hint="One per line, for example newco.in. Staff and candidates are matched against these. You can also add them later on the company settings."
        />
        <div className="flex flex-col gap-1">
          <TextField<WizardValues>
            name="origins"
            label="Allowed browser origins"
            multiline
            rows={3}
            autoComplete="off"
            hint="Websites allowed to call the careers API, for example https://newco.in. Filled in from the domains; edit freely."
          />
          <div>
            <Button
              size="small"
              onClick={() =>
                setValue("origins", originsFromDomains(domains), {
                  shouldDirty: false,
                  shouldValidate: true,
                })
              }
            >
              Fill from the domains
            </Button>
          </div>
        </div>
      </fieldset>
      <fieldset className="m-0 flex flex-col gap-3 border-0 p-0">
        <legend className="mb-1 p-0 text-sm font-semibold text-ink-1">Branding</legend>
        <SelectField<WizardValues>
          name="brandingSource"
          label="Start from the look of"
          options={sourceOptions.slice(1)}
          placeholder={sourceOptions[0]?.label ?? "Default look"}
          hint="Copies that company's colours, fonts and logo. You can change the colours below, and everything later on the company settings."
          disabled={loading}
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <ColourField<WizardValues> name="primary" label="Primary colour" required />
          <ColourField<WizardValues> name="accent" label="Accent colour" required />
        </div>
        <Alert severity="info" icon={false} role="note">
          Mail server passwords and senders are never copied. The new company sets them up itself on
          the set-up checklist.
        </Alert>
      </fieldset>
    </div>
  );
}
