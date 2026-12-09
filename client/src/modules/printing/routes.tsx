import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
// Print routes live outside /c/:company: the company comes from ?company=<slug>. They carry no
// permission key here; the server checks applications.print on the job for every request.
export const routes: ModuleRoute[] = [
  {
    path: "/print/applications/:id/sheet",
    area: "print",
    title: "Interview sheet",
    load: () => import("./pages/ApplicationSheetPage"),
  },
  {
    path: "/print/batches/:id/sheets",
    area: "print",
    title: "Interview sheets",
    load: () => import("./pages/BatchSheetsPage"),
  },
];
