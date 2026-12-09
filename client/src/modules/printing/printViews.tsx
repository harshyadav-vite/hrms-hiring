import type { PrintView } from "@/app/registry-types";
import ApplicationSheetPage from "./pages/ApplicationSheetPage";
import BatchSheetsPage from "./pages/BatchSheetsPage";

/** CONTRACTS 9.5 `printViews`: the A4 views of this module (routes in routes.tsx mount the same pages). */
export const printViews: PrintView[] = [
  { id: "interview-sheet", Component: ApplicationSheetPage },
  { id: "batch-sheets", Component: BatchSheetsPage },
];
