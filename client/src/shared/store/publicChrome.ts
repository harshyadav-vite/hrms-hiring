import { useEffect } from "react";
import { create } from "zustand";
import { applyBranding, type Branding } from "@/theme/branding";

interface PublicChromeState {
  companyName: string | null;
  logoUrl: string | null;
  set(name: string | null, logoUrl: string | null): void;
}

/** What the public header shows. Pages tell it which company they belong to (usePublicBranding). */
export const usePublicChrome = create<PublicChromeState>()((set) => ({
  companyName: null,
  logoUrl: null,
  set: (companyName, logoUrl) => set({ companyName, logoUrl }),
}));

/**
 * Public pages (careers, status) call this with the company they show: the header takes its name and
 * logo and the page takes its colours. Everything is undone when the page unmounts.
 */
export function usePublicBranding(info: {
  companyName?: string;
  logoUrl?: string;
  branding?: Branding | null;
}) {
  const { companyName, logoUrl, branding } = info;
  const logo = logoUrl ?? branding?.logoUrl ?? null;
  const primary = branding?.primary;
  const accent = branding?.accent;
  const headingFont = branding?.headingFont;
  const bodyFont = branding?.bodyFont;
  useEffect(() => {
    usePublicChrome.getState().set(companyName ?? null, logo);
    applyBranding({
      ...(primary ? { primary } : {}),
      ...(accent ? { accent } : {}),
      ...(headingFont ? { headingFont } : {}),
      ...(bodyFont ? { bodyFont } : {}),
    });
    return () => {
      usePublicChrome.getState().set(null, null);
      applyBranding(null);
    };
  }, [companyName, logo, primary, accent, headingFont, bodyFont]);
}
