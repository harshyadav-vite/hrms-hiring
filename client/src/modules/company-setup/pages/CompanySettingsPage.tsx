import { Alert, Button } from "@mui/material";
import {
  useAllowedDomains,
  useAllowedOrigins,
  useCompanySettings,
  useSaveAllowedDomains,
  useSaveAllowedOrigins,
} from "@/api/hooks/companies";
import { useCompany } from "@/shared/auth";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { BrandingCard } from "../components/BrandingCard";
import { LineListCard } from "../components/LineListCard";
import { ProfileForm } from "../components/ProfileForm";
import { SetupChecklistBanner } from "../components/SetupChecklistBanner";
import { checkDomains, checkOrigins } from "../schemas";

export default function CompanySettingsPage() {
  const { slug, company } = useCompany();
  const settings = useCompanySettings(slug);
  const domains = useAllowedDomains(slug);
  const origins = useAllowedOrigins(slug);
  const saveDomains = useSaveAllowedDomains(slug);
  const saveOrigins = useSaveAllowedOrigins(slug);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <PageHeader
        title="Company settings"
        subtitle={`${company.name}: details, branding, email domains and browser origins`}
      />
      <SetupChecklistBanner company={slug} />
      {settings.isError ? (
        <Alert
          severity="error"
          role="alert"
          action={
            <Button color="inherit" size="small" onClick={() => void settings.refetch()}>
              Try again
            </Button>
          }
        >
          Could not load the company settings.
        </Alert>
      ) : settings.data ? (
        <>
          <ProfileForm company={slug} settings={settings.data} />
          <BrandingCard company={slug} settings={settings.data} />
        </>
      ) : (
        <p role="status" className="m-0 text-ink-3">
          Loading company settings…
        </p>
      )}

      <LineListCard
        title="Allowed email domains"
        description="Mail for this company can only be sent from, and copied to, these domains. Exact match only: subdomains and look-alikes are refused."
        label="Domains (one per line)"
        hint="For example vdtc.co.in. No wildcards, no https://, no @."
        fieldName="domains"
        values={domains.data?.domains}
        check={checkDomains}
        save={(lines) => saveDomains.mutateAsync(lines)}
        extra={
          domains.data?.devExceptionDomains.length ? (
            <p className="m-0 mt-2 text-xs text-ink-3">
              Development only: mail from {domains.data.devExceptionDomains.join(", ")} is also
              accepted for testing. This never applies in production.
            </p>
          ) : null
        }
      />

      <LineListCard
        title="Allowed browser origins"
        description="Websites that may call the public careers endpoints from a browser (CORS). Changes apply within seconds."
        label="Origins (one per line)"
        hint="For example https://vdtc.co.in and https://www.vdtc.co.in. https only (http://localhost works in development)."
        fieldName="origins"
        values={origins.data?.origins}
        check={checkOrigins}
        save={(lines) => saveOrigins.mutateAsync(lines)}
      />
    </div>
  );
}
