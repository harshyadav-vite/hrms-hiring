import type { AdminCompany } from "@/api/hooks/adminCompanies";
import { makeCompany, makeMe } from "@/test/fixtures";

export function makeAdminCompany(over: Partial<AdminCompany> = {}): AdminCompany {
  return {
    id: "c-1",
    name: "V. D. Tiwari & Co.",
    legalName: "V. D. Tiwari & Co.",
    code: "VDTC",
    slug: "vdtc",
    status: "active",
    setup: { smtpOk: true, domainsOk: true, senderOk: false, complete: false },
    peopleCount: 7,
    openJobs: 0,
    createdAt: "2026-11-01T09:00:00Z",
    updatedAt: "2026-11-30T09:00:00Z",
    deactivatedAt: null,
    deactivationReason: "",
    logoUrl: null,
    brandTokens: { primary: "#112233", accent: "#445566" },
    allowedEmailDomains: ["vdtc.co.in"],
    allowedOrigins: ["https://vdtc.co.in"],
    ...over,
  };
}

export const techAdminMe = (slugs: string[] = ["vdtc", "vite"]) =>
  makeMe({
    user: {
      id: "ta",
      email: "tech@vite.co.in",
      fullName: "Technical Admin",
      employeeId: "TA-0001",
      isTechnicalAdmin: true,
      mustChangePassword: false,
    },
    companies: slugs.map((slug) => makeCompany({ slug })),
    defaultCompany: slugs[0] ?? null,
  });

export function listBody<T>(rows: T[]) {
  return { results: rows, nextCursor: null, prevCursor: null, count: rows.length };
}
