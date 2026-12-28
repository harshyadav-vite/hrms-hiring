import { Alert, Button, OutlinedInput, Switch } from "@mui/material";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError, toastApiError } from "@/api/errors";
import { useSaveWhatsApp, useWhatsAppSettings, type WhatsAppSettings } from "@/api/hooks/messages";
import { SecretInput } from "@/modules/company-setup/components/SecretInput";
import { useCompany } from "@/shared/auth";
import { FieldShell, TextField } from "@/shared/components/fields";
import { FieldGroup } from "@/shared/components/layout-kit";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";

interface Values {
  providerName: string;
  apiBaseUrl: string;
  senderNumber: string;
  accessToken: string;
  webhookSecret: string;
  /** Template name and comma-separated parameter names, by email type. */
  templates: Record<string, { providerTemplate: string; params: string }>;
}

function toValues(s: WhatsAppSettings | undefined): Values {
  return {
    providerName: s?.providerName ?? "",
    apiBaseUrl: s?.apiBaseUrl ?? "",
    senderNumber: s?.senderNumber ?? "",
    accessToken: "", // never pre-filled
    webhookSecret: "",
    templates: Object.fromEntries(
      (s?.templates ?? []).map((t) => [
        t.emailType,
        { providerTemplate: t.providerTemplate, params: t.params.join(", ") },
      ]),
    ),
  };
}

/** `/c/<co>/settings/whatsapp`: the structure is saved, but the On switch stays locked (no provider). */
export default function WhatsAppPage() {
  const { slug } = useCompany();
  const settings = useWhatsAppSettings(slug);
  const save = useSaveWhatsApp(slug);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ defaultValues: toValues(undefined) });
  const data = settings.data;

  useEffect(() => {
    if (data && !form.formState.isDirty) form.reset(toValues(data));
  }, [data, form]);

  const submit = form.handleSubmit(async (v) => {
    setFormError(null);
    try {
      const saved = await save.mutateAsync({
        providerName: v.providerName.trim(),
        apiBaseUrl: v.apiBaseUrl.trim(),
        senderNumber: v.senderNumber.trim(),
        ...(v.accessToken ? { accessToken: v.accessToken } : {}),
        ...(v.webhookSecret ? { webhookSecret: v.webhookSecret } : {}),
        templates: (data?.templates ?? []).map((t) => ({
          emailType: t.emailType,
          providerTemplate: (v.templates[t.emailType]?.providerTemplate ?? "").trim(),
          params: (v.templates[t.emailType]?.params ?? "")
            .split(",")
            .map((p) => p.trim())
            .filter(Boolean),
        })),
        expectedUpdatedAt: data?.updatedAt ?? null,
      });
      form.reset(toValues(saved));
      toast.success("WhatsApp settings saved. WhatsApp stays off: no provider is connected.");
    } catch (e) {
      const rows = Object.entries(normalizeError(e).fieldErrors).filter(([k]) =>
        k.startsWith("templates"),
      );
      if (rows.length > 0) {
        const labels = data?.templates ?? [];
        setFormError(
          rows
            .map(
              ([k, msgs]) =>
                `${labels[Number(k.split(".")[1])]?.label ?? "Template"}: ${msgs.join(" ")}`,
            )
            .join(" "),
        );
      }
      if (!applyFieldErrors(e, form.setError) && rows.length === 0)
        toastApiError(e, "Could not save the settings");
    }
  });

  if (settings.isLoading) return <p role="status">Loading the WhatsApp settings…</p>;
  if (settings.isError || !data) return <p role="alert">Could not load the WhatsApp settings.</p>;

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      noValidate
    >
      <PageHeader
        title="WhatsApp"
        subtitle="The structure for WhatsApp messages is ready, but nothing is sent in this release."
      />
      {formError ? <Alert severity="error">{formError}</Alert> : null}

      <div className="flex items-center gap-3">
        <Switch
          checked={false}
          disabled
          slotProps={{ input: { "aria-label": "WhatsApp is on", "aria-describedby": "wa-locked" } }}
        />
        <span id="wa-locked" className="text-sm">
          Off. <strong>{data.lockedReason}</strong>: the switch is locked until a provider is
          connected.
        </span>
      </div>

      <FieldGroup title="Provider">
        <TextField<Values>
          name="providerName"
          label="Provider name"
          hint="The company that runs your WhatsApp Business number."
          control={form.control}
        />
        <TextField<Values>
          name="apiBaseUrl"
          label="API base URL"
          hint="An https address."
          control={form.control}
        />
        <TextField<Values>
          name="senderNumber"
          label="Sender number"
          hint="With the country code, for example +91 98765 43210."
          control={form.control}
        />
      </FieldGroup>

      <FieldGroup
        title="Keys"
        description="Saved keys are never shown again. Leave a field empty to keep what is saved."
      >
        <SecretInput<Values>
          name="accessToken"
          label="Access token"
          isSet={data.accessTokenSet}
          control={form.control}
        />
        <SecretInput<Values>
          name="webhookSecret"
          label="Webhook secret"
          isSet={data.webhookSecretSet}
          hint="Used to check the signature of messages the provider sends back."
          control={form.control}
        />
      </FieldGroup>

      <section aria-label="Template map" className="flex flex-col gap-2">
        <h2 className="m-0 text-h3 font-semibold text-ink-1">Template map</h2>
        <p className="m-0 text-sm text-ink-3">
          For each email, the name of the provider&apos;s approved WhatsApp template and the
          parameters it takes, in order (separated by commas). Leave blank for no WhatsApp message.
        </p>
        <div className="flex flex-col gap-2">
          {data.templates.map((t) => (
            <div key={t.emailType} className="grid items-end gap-2 md:grid-cols-[14rem_1fr_1fr]">
              <span className="pb-2 text-sm font-semibold text-ink-1">{t.label}</span>
              <FieldShell label={`${t.label}: provider template`}>
                {(a11y) => (
                  <OutlinedInput
                    id={a11y.id}
                    fullWidth
                    {...form.register(`templates.${t.emailType}.providerTemplate`)}
                  />
                )}
              </FieldShell>
              <FieldShell label={`${t.label}: parameters`}>
                {(a11y) => (
                  <OutlinedInput
                    id={a11y.id}
                    fullWidth
                    {...form.register(`templates.${t.emailType}.params`)}
                  />
                )}
              </FieldShell>
            </div>
          ))}
        </div>
      </section>

      <div>
        <Button
          type="submit"
          variant="contained"
          disabled={save.isPending || !form.formState.isDirty}
        >
          {save.isPending ? "Saving…" : "Save WhatsApp settings"}
        </Button>
      </div>
    </form>
  );
}
