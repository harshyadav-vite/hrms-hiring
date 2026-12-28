import { Button } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router";
import { fetchJobQr, useJob, type JobDetail } from "@/api/hooks/jobs";
import { useMe } from "@/shared/auth";
import { ForbiddenPage, Icon, LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PrintLayout } from "@/shared/components/print";
import { statusLabel } from "@/shared/status";
import { formatExperience } from "@/shared/utils/format";

function useQrUrl(company: string, jobId: string): string | null {
  const qr = useQuery({
    queryKey: ["jobs", company, "detail", jobId, "qr", "svg"],
    queryFn: () => fetchJobQr(company, jobId, "svg"),
    staleTime: 5 * 60_000,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!qr.data) return undefined;
    // The SVG is shown through <img>, so nothing in it can run as script.
    const objectUrl = URL.createObjectURL(qr.data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [qr.data]);
  return url;
}

function Poster({ job, company, qrUrl }: { job: JobDetail; company: string; qrUrl: string | null }) {
  const me = useMe();
  const companyInfo = me.companies.find((c) => c.slug === company);
  const facts = [
    job.department.name,
    job.locations.map((l) => l.name).join(", "),
    job.employmentType?.name,
    job.expMax
      ? `${formatExperience(job.expMin.years, job.expMin.months)} to ${formatExperience(job.expMax.years, job.expMax.months)}`
      : null,
  ].filter((x): x is string => Boolean(x));
  return (
    <PrintLayout
      companyName={companyInfo?.name ?? company}
      logoUrl={companyInfo?.branding.logoUrl ?? null}
      printedBy={me.user.fullName}
      printedAt={new Date()}
    >
      <div className="flex flex-col items-center gap-6 pt-12 text-center">
        <p className="m-0 text-lg uppercase tracking-widest text-ink-3">We are hiring</p>
        <h1 className="m-0 text-5xl font-semibold text-ink-1" style={{ fontFamily: "var(--font-heading)" }}>
          {job.title}
        </h1>
        {facts.length > 0 ? <p className="m-0 text-xl text-ink-2">{facts.join(" · ")}</p> : null}
        {qrUrl ? (
          <img
            src={qrUrl}
            alt={`QR code to apply for ${job.title}`}
            className="h-[110mm] w-[110mm]"
          />
        ) : (
          <div className="flex h-[110mm] w-[110mm] items-center justify-center text-ink-3">
            Preparing the QR code…
          </div>
        )}
        <p className="m-0 text-2xl font-medium text-ink-1">Scan to apply</p>
        <p className="m-0 break-all text-lg text-ink-2">{job.publicUrl}</p>
        {job.state === "published" ? null : (
          <p className="m-0 text-sm text-ink-3 print:hidden">
            This post is {statusLabel("job", job.state).toLowerCase()}. The link works only once it is published.
          </p>
        )}
      </div>
    </PrintLayout>
  );
}

/** /print/jobs/:id/poster?company=<slug>: an A4 poster with the logo, the title, the QR code and the link (F14). */
export default function JobPosterPage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const me = useMe();
  const company = params.get("company") ?? me.defaultCompany ?? "";
  const known = me.companies.some((c) => c.slug === company);
  const job = useJob(known ? company : "", id ?? "");
  const qrUrl = useQrUrl(company, id ?? "");
  if (!id || !known) return <NotFoundPage standalone />;
  if (job.isPending) return <LoadingScreen label="Preparing the poster…" />;
  if (job.isError || !job.data) {
    return job.error && (job.error as { status?: number }).status === 403 ? (
      <ForbiddenPage standalone />
    ) : (
      <NotFoundPage standalone />
    );
  }
  return (
    <>
      <div className="flex items-center justify-end gap-2 p-3 print:hidden">
        <Button
          variant="contained"
          startIcon={<Icon name="Printer" size={15} decorative />}
          onClick={() => window.print()}
          disabled={!qrUrl}
        >
          Print poster
        </Button>
      </div>
      <Poster job={job.data} company={company} qrUrl={qrUrl} />
    </>
  );
}
