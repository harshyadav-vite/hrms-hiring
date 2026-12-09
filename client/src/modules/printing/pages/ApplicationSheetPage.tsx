import { useParams } from "react-router";
import { normalizeError } from "@/api/errors";
import { usePrintSheet } from "@/api/hooks/printing";
import { ForbiddenPage, LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PrintFrame, usePrintCompany } from "../components/PrintShell";
import { SheetView } from "../components/SheetView";

/** `/print/applications/:id/sheet?company=<slug>`: one candidate's A4 interview sheet (H15, AS-18). */
export default function ApplicationSheetPage() {
  const { id = "" } = useParams();
  const company = usePrintCompany();
  const sheet = usePrintSheet(company ?? "", id);
  if (!company || !id) return <NotFoundPage standalone />;
  if (sheet.isPending) return <LoadingScreen label="Preparing the interview sheet…" />;
  if (sheet.isError) {
    return normalizeError(sheet.error).status === 403 ? (
      <ForbiddenPage standalone />
    ) : (
      <NotFoundPage standalone />
    );
  }
  const data = sheet.data;
  return (
    <PrintFrame
      companyName={data.company.name}
      logoUrl={data.company.logoUrl}
      printedBy={data.printedBy}
      printedAt={data.printedAt}
      ready
      buttonLabel="Print sheet"
    >
      <SheetView sheet={data} />
    </PrintFrame>
  );
}
