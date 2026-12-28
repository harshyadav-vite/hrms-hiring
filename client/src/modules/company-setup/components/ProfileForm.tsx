import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useUpdateSettings, type CompanySettings } from "@/api/hooks/companies";
import { TextField, focusFirstInvalid } from "@/shared/components/fields";
import { profileSchema, type ProfileValues } from "../schemas";

function toValues(s: CompanySettings): ProfileValues {
  return {
    name: s.name,
    legalName: s.legalName,
    code: s.code,
    address: s.address,
    declarationText: s.declarationText,
  };
}

export function ProfileForm({ company, settings }: { company: string; settings: CompanySettings }) {
  const update = useUpdateSettings(company);
  const form = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: toValues(settings),
  });
  useEffect(() => {
    if (!form.formState.isDirty) form.reset(toValues(settings));
  }, [settings, form]);

  const submit = form.handleSubmit(
    async (values) => {
      try {
        const saved = await update.mutateAsync({
          ...values,
          expectedUpdatedAt: settings.updatedAt,
        });
        form.reset(toValues(saved));
        toast.success("Company details saved");
      } catch (e) {
        const error = normalizeError(e);
        if (!applyFieldErrors(error, form.setError)) {
          toast.error(error.detail || error.title);
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  return (
    <section
      aria-labelledby="profile-title"
      className="rounded-lg border border-line bg-surface p-4"
    >
      <h2 id="profile-title" className="m-0 mb-3 text-base font-semibold">
        Company details
      </h2>
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
        {update.isError && !Object.keys(form.formState.errors).length ? (
          <Alert severity="error" role="alert">
            {update.error.detail || update.error.title}
          </Alert>
        ) : null}
        <TextField<ProfileValues>
          control={form.control}
          name="name"
          label="Company name"
          required
        />
        <TextField<ProfileValues>
          control={form.control}
          name="legalName"
          label="Legal name"
          hint="Shown on letters. Placeholder until the registered name is confirmed."
        />
        <TextField<ProfileValues>
          control={form.control}
          name="code"
          label="Short code"
          required
          hint="Used in application, requisition and offer numbers. Changing it affects new numbers only."
        />
        <TextField<ProfileValues>
          control={form.control}
          name="address"
          label="Address"
          multiline
          rows={3}
          hint="The registered office address. Put each line on its own line."
        />
        <TextField<ProfileValues>
          control={form.control}
          name="declarationText"
          label="Candidate declaration"
          required
          multiline
          rows={3}
          hint="The sentence candidates confirm when they apply."
        />
        <div>
          <Button type="submit" variant="contained" disabled={update.isPending}>
            {update.isPending ? "Saving…" : "Save details"}
          </Button>
        </div>
      </form>
    </section>
  );
}
