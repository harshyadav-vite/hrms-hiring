import { zodResolver } from "@hookform/resolvers/zod";
import { Button } from "@mui/material";
import { useEffect, useRef } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { apiUrl } from "@/api/apiBase";
import { applyFieldErrors, toastApiError } from "@/api/errors";
import {
  useRemoveLogo,
  useUpdateSettings,
  useUploadLogo,
  type CompanySettings,
} from "@/api/hooks/companies";
import { useConfirm } from "@/shared/components/confirm";
import { ColourField, SelectField, focusFirstInvalid } from "@/shared/components/fields";
import { readableOn } from "@/theme/contrast";
import { FONT_OPTIONS, brandingSchema, type BrandingValues } from "../schemas";

const FONTS = FONT_OPTIONS.map((f) => ({ value: f, label: f }));
const MAX_LOGO_BYTES = 1024 * 1024;

function toValues(s: CompanySettings): BrandingValues {
  const t = s.brandTokens;
  const known = (f: string) => (FONT_OPTIONS as readonly string[]).includes(f);
  return {
    primary: t.primary,
    accent: t.accent,
    headingFont: (known(t.headingFont)
      ? t.headingFont
      : "Cormorant Garamond") as BrandingValues["headingFont"],
    bodyFont: (known(t.bodyFont) ? t.bodyFont : "Inter") as BrandingValues["bodyFont"],
  };
}

/** What candidates will see: a header in the primary colour, headings, an accent button. */
export function BrandPreview({
  tokens,
  logoUrl,
  name,
}: {
  tokens: BrandingValues;
  logoUrl: string | null;
  name: string;
}) {
  const valid = (c: string) => /^#[0-9A-Fa-f]{6}$/.test(c);
  const primary = valid(tokens.primary) ? tokens.primary : "#1B2A4A";
  const accent = valid(tokens.accent) ? tokens.accent : "#E8692E";
  return (
    <div
      aria-label="Branding preview"
      role="group"
      className="overflow-hidden rounded-lg border border-line"
      style={{ fontFamily: `"${tokens.bodyFont}", sans-serif` }}
    >
      <div
        className="flex items-center gap-3 px-4 py-3"
        style={{ background: primary, color: readableOn(primary) }}
      >
        {logoUrl ? (
          <img
            src={apiUrl(logoUrl)}
            alt={`${name} logo`}
            className="h-8 max-w-[8rem] object-contain"
          />
        ) : null}
        <span style={{ fontFamily: `"${tokens.headingFont}", serif`, fontSize: 20 }}>{name}</span>
      </div>
      <div className="p-4">
        <p style={{ fontFamily: `"${tokens.headingFont}", serif`, fontSize: 22, margin: 0 }}>
          Careers
        </p>
        <p className="mt-1 mb-3">Join our team. Apply in a few minutes.</p>
        <span
          className="inline-block rounded px-3 py-1.5 text-sm font-semibold"
          style={{ background: accent, color: readableOn(accent) }}
        >
          Apply now
        </span>
      </div>
    </div>
  );
}

export function BrandingCard({
  company,
  settings,
}: {
  company: string;
  settings: CompanySettings;
}) {
  const update = useUpdateSettings(company);
  const upload = useUploadLogo(company);
  const remove = useRemoveLogo(company);
  const confirm = useConfirm();
  const fileInput = useRef<HTMLInputElement>(null);
  const form = useForm<BrandingValues>({
    resolver: zodResolver(brandingSchema),
    defaultValues: toValues(settings),
  });
  useEffect(() => {
    if (!form.formState.isDirty) form.reset(toValues(settings));
  }, [settings, form]);
  const live = useWatch({ control: form.control });
  const preview: BrandingValues = { ...toValues(settings), ...live } as BrandingValues;

  const submit = form.handleSubmit(
    async (values) => {
      try {
        const saved = await update.mutateAsync({
          brandTokens: values,
          expectedUpdatedAt: settings.updatedAt,
        });
        form.reset(toValues(saved));
        toast.success("Branding saved");
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) toastApiError(e, "Could not save branding");
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    if (!/\.(png|jpe?g)$/i.test(file.name)) {
      toast.error("Choose a PNG or JPG image.");
      return;
    }
    if (file.size > MAX_LOGO_BYTES) {
      toast.error("The logo must be 1 MB or smaller.");
      return;
    }
    try {
      await upload.mutateAsync(file);
      toast.success("Logo uploaded");
    } catch (e) {
      toastApiError(e, "Could not upload the logo");
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const removeLogo = async () => {
    const ok = await confirm({
      title: "Remove the logo?",
      body: "Public pages and print sheets will show the company name only.",
      confirmLabel: "Remove logo",
      tone: "danger",
    });
    if (!ok) return;
    try {
      await remove.mutateAsync();
      toast.success("Logo removed");
    } catch (e) {
      toastApiError(e, "Could not remove the logo");
    }
  };

  return (
    <section aria-labelledby="brand-title" className="rounded-lg border border-line bg-surface p-4">
      <h2 id="brand-title" className="m-0 text-base font-semibold">
        Branding and logo
      </h2>
      <p className="m-0 mb-3 mt-0.5 text-ink-3">
        The colours and fonts are used on the careers, application and status pages that candidates
        see. Staff screens always use the HRMS colours; the logo also shows in the top bar.
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
          <ColourField<BrandingValues>
            control={form.control}
            name="primary"
            label="Primary colour"
            required
            hint="Hex, for example #1B2A4A"
          />
          <ColourField<BrandingValues>
            control={form.control}
            name="accent"
            label="Accent colour"
            required
            hint="Hex, for example #E8692E"
          />
          <SelectField<BrandingValues>
            control={form.control}
            name="headingFont"
            label="Heading font"
            options={FONTS}
            required
          />
          <SelectField<BrandingValues>
            control={form.control}
            name="bodyFont"
            label="Body font"
            options={FONTS}
            required
          />
          <div>
            <Button type="submit" variant="contained" disabled={update.isPending}>
              {update.isPending ? "Saving…" : "Save branding"}
            </Button>
          </div>
        </form>
        <div className="flex flex-col gap-3">
          <BrandPreview tokens={preview} logoUrl={settings.logoUrl} name={settings.name} />
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={fileInput}
              id="logo-file"
              aria-label="Company logo file (PNG or JPG, up to 1 MB)"
              type="file"
              accept=".png,.jpg,.jpeg,image/png,image/jpeg"
              className="sr-only"
              onChange={(e) => void onFile(e.target.files?.[0])}
            />
            <Button
              component="label"
              htmlFor="logo-file"
              variant="outlined"
              disabled={upload.isPending}
            >
              {upload.isPending ? "Uploading…" : settings.logoUrl ? "Replace logo" : "Upload logo"}
            </Button>
            {settings.logoUrl ? (
              <Button variant="text" color="error" onClick={() => void removeLogo()}>
                Remove logo
              </Button>
            ) : null}
            <span className="text-xs text-ink-3">PNG or JPG, up to 1 MB.</span>
          </div>
        </div>
      </div>
    </section>
  );
}
