import { usePublicCompany, type PublicBranding } from "@/api/hooks/careers";
import { usePublicBranding } from "@/shared/store/publicChrome";
import type { Branding } from "@/theme/branding";

/** The API sends `null` for a value the company has not set; the theme wants it absent. */
function toBranding(b: PublicBranding): Branding {
  return {
    ...(b.primary ? { primary: b.primary } : {}),
    ...(b.accent ? { accent: b.accent } : {}),
    ...(b.headingFont ? { headingFont: b.headingFont } : {}),
    ...(b.bodyFont ? { bodyFont: b.bodyFont } : {}),
    ...(b.logoUrl ? { logoUrl: b.logoUrl } : {}),
  };
}

/**
 * Load a company's public profile and brand the page: the public layout's header takes its name and
 * logo, and the page takes its colours and fonts (undone when the page unmounts). Returns the query
 * so the page can show "company not found" on a 404.
 */
export function useCompanyBranding(slug: string) {
  const query = usePublicCompany(slug);
  const company = query.data;
  usePublicBranding({
    ...(company ? { companyName: company.name, branding: toBranding(company.branding) } : {}),
  });
  return query;
}
