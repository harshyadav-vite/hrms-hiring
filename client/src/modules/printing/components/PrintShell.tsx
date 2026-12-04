import { Button } from "@mui/material";
import { useEffect, useRef, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useMe } from "@/shared/auth";
import { Icon } from "@/shared/components/feedback";
import { PrintLayout } from "@/shared/components/print";

/** The company a print route works in: `?company=<slug>`, checked against the user's companies. */
export function usePrintCompany(): string | null {
  const [params] = useSearchParams();
  const me = useMe();
  const slug = params.get("company") ?? me.defaultCompany ?? "";
  return me.companies.some((c) => c.slug === slug) ? slug : null;
}

/**
 * Header, repeating footer and a Print button (hidden on paper). The browser's print dialog opens
 * once, after the sheets are on the page (`ready`).
 */
export function PrintFrame({
  companyName,
  logoUrl,
  printedBy,
  printedAt,
  ready,
  buttonLabel,
  children,
}: {
  companyName: string;
  logoUrl: string | null;
  printedBy: string;
  printedAt: string;
  ready: boolean;
  buttonLabel: string;
  children: ReactNode;
}) {
  const printed = useRef(false);
  useEffect(() => {
    if (!ready || printed.current) return undefined;
    // A moment after paint so the logo and fonts are laid out before the dialog opens.
    const timer = window.setTimeout(() => {
      printed.current = true;
      window.print();
    }, 300);
    return () => window.clearTimeout(timer);
  }, [ready]);
  return (
    <>
      <div className="flex items-center justify-end gap-2 p-3 print:hidden">
        <Button
          variant="contained"
          startIcon={<Icon name="Printer" size={15} decorative />}
          onClick={() => window.print()}
          disabled={!ready}
        >
          {buttonLabel}
        </Button>
      </div>
      <PrintLayout
        companyName={companyName}
        logoUrl={logoUrl}
        printedBy={printedBy}
        printedAt={printedAt}
      >
        {children}
      </PrintLayout>
    </>
  );
}
