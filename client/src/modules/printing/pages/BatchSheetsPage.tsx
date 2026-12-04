import { useParams } from "react-router";
import { normalizeError } from "@/api/errors";
import { useBatchSheets } from "@/api/hooks/printing";
import { useMe } from "@/shared/auth";
import { ForbiddenPage, LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PrintFrame, usePrintCompany } from "../components/PrintShell";
import { SheetView } from "../components/SheetView";

/** `/print/batches/:id/sheets?company=<slug>`: every sheet of an interview day, one per page, in slot order. */
export default function BatchSheetsPage() {
  const { id = "" } = useParams();
  const company = usePrintCompany();
  const me = useMe();
  const batch = useBatchSheets(company ?? "", id);
  if (!company || !id) return <NotFoundPage standalone />;
  if (batch.isPending) return <LoadingScreen label="Preparing the interview sheets…" />;
  if (batch.isError) {
    return normalizeError(batch.error).status === 403 ? (
      <ForbiddenPage standalone />
    ) : (
      <NotFoundPage standalone />
    );
  }
  const data = batch.data;
  const info = me.companies.find((c) => c.slug === company);
  if (data.sheets.length === 0) {
    return (
      <p role="status" className="p-6 text-sm text-ink-2">
        There are no candidates to print on this interview day.
      </p>
    );
  }
  return (
    <PrintFrame
      companyName={data.sheets[0]?.company.name ?? info?.name ?? company}
      logoUrl={data.sheets[0]?.company.logoUrl ?? null}
      printedBy={data.printedBy}
      printedAt={data.printedAt}
      ready
      buttonLabel={`Print ${data.sheets.length} ${data.sheets.length === 1 ? "sheet" : "sheets"}`}
    >
      {data.sheets.map((sheet) => (
        <SheetView key={sheet.applicationId} sheet={sheet} />
      ))}
    </PrintFrame>
  );
}
