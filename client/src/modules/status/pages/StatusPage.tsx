import { Alert, Button } from "@mui/material";
import { useEffect, useRef } from "react";
import { useParams } from "react-router";
import { normalizeError } from "@/api/errors";
import {
  COMPANY_INACTIVE_CODE,
  COMPANY_INACTIVE_MESSAGE,
  useStatus,
  useWithdraw,
  type StatusPayload,
} from "@/api/hooks/status";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback/Screens";
import { OtpStep } from "@/shared/public";
import { usePublicBranding } from "@/shared/store/publicChrome";
import { formatDateLong } from "@/shared/utils/format";
import { Timeline } from "../components/Timeline";
import { SectionHost } from "../sectionHost";

const TONES: Record<string, Tone> = {
  Received: "info",
  "Under review": "info",
  Interview: "accent",
  "Documents requested": "warning",
  "Offer letter": "accent",
  Hired: "success",
  "Not selected": "neutral",
  Withdrawn: "neutral",
  "Offer declined": "neutral",
};

/** The link carries a secret: keep it out of Referer headers and search engines while this page is open. */
function useQuietPage() {
  useEffect(() => {
    const added: HTMLMetaElement[] = [];
    for (const [name, content] of [
      ["referrer", "no-referrer"],
      ["robots", "noindex, nofollow"],
    ] as const) {
      const meta = document.createElement("meta");
      meta.name = name;
      meta.content = content;
      document.head.appendChild(meta);
      added.push(meta);
    }
    return () => added.forEach((m) => m.remove());
  }, []);
}

function ClosedNotice({ data }: { data: StatusPayload }) {
  const { status } = data.application;
  const last = data.timeline[data.timeline.length - 1];
  const when = last ? ` on ${formatDateLong(last.at)}` : "";
  if (status === "Hired") {
    return (
      <Alert severity="success" role="status">
        Congratulations. You have been selected. The company will contact you about joining.
      </Alert>
    );
  }
  if (status === "Withdrawn") {
    return (
      <Alert severity="info" role="status">
        You withdrew this application{when}. If you change your mind, you can apply again while the
        job is open.
      </Alert>
    );
  }
  return (
    <Alert severity="info" role="status">
      Thank you for your interest. We will not be taking this application further{when}.
    </Alert>
  );
}

function Summary({ data }: { data: StatusPayload }) {
  const a = data.application;
  const rows: Array<[string, React.ReactNode]> = [
    ["Application number", <span className="whitespace-nowrap">{a.number}</span>],
    ["Job", a.jobTitle],
    ["Company", a.companyName],
    ["Applied on", formatDateLong(a.submittedAt)],
  ];
  return (
    <dl className="m-0 grid gap-x-6 gap-y-3 rounded-lg border border-line bg-surface p-4 sm:grid-cols-2">
      {rows.map(([label, value]) => (
        <div key={label} className="flex flex-col">
          <dt className="text-sm font-semibold text-ink-3">{label}</dt>
          <dd className="m-0 break-words text-ink-1">{value}</dd>
        </div>
      ))}
      <div className="flex flex-col sm:col-span-2">
        <dt className="text-sm font-semibold text-ink-3">Where it stands</dt>
        <dd className="m-0 mt-1">
          <ToneChip tone={TONES[a.status] ?? "neutral"} label={a.status} />
        </dd>
      </div>
    </dl>
  );
}

function StatusBody({
  token,
  data,
  refresh,
}: {
  token: string;
  data: StatusPayload;
  refresh(): void;
}) {
  const confirm = useConfirm();
  const withdraw = useWithdraw(token);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const notice = useRef<HTMLDivElement>(null);
  usePublicBranding({
    companyName: data.application.companyName,
    branding: {
      ...(data.branding.primary ? { primary: data.branding.primary } : {}),
      ...(data.branding.accent ? { accent: data.branding.accent } : {}),
      ...(data.branding.headingFont ? { headingFont: data.branding.headingFont } : {}),
      ...(data.branding.bodyFont ? { bodyFont: data.branding.bodyFont } : {}),
      ...(data.branding.logoUrl ? { logoUrl: data.branding.logoUrl } : {}),
    },
  });
  useEffect(() => {
    headingRef.current?.focus();
  }, []);

  const onWithdraw = async () => {
    const answer = await confirm({
      title: "Withdraw your application?",
      body: `Your application ${data.application.number} for ${data.application.jobTitle} will be closed. You can apply again later while the job is open.`,
      confirmLabel: "Withdraw application",
      tone: "danger",
      reason: {
        label: "Reason (optional)",
        required: false,
        options: data.reasonOptions?.candidateWithdraw,
      },
    });
    if (!answer) return;
    try {
      await withdraw.mutateAsync(answer.reason?.trim() ? { reason: answer.reason.trim() } : {});
      // Move focus to the changed status so it is read out.
      setTimeout(() => notice.current?.focus(), 0);
    } catch (e) {
      const err = normalizeError(e);
      if (err.code === "OTP_REQUIRED" || err.code === COMPANY_INACTIVE_CODE) refresh();
      // ALREADY_IN_STAGE: another tab withdrew it; the refreshed page shows the real state.
      else if (err.code === "ALREADY_IN_STAGE" || err.code === "STATE_NOT_ALLOWED") refresh();
    }
  };

  const withdrawError = withdraw.error
    ? withdraw.error.code === COMPANY_INACTIVE_CODE
      ? COMPANY_INACTIVE_MESSAGE
      : withdraw.error.code === "ALREADY_IN_STAGE" || withdraw.error.code === "STATE_NOT_ALLOWED"
        ? withdraw.error.detail
        : withdraw.error.code === "OTP_REQUIRED"
          ? ""
          : withdraw.error.detail || withdraw.error.title
    : "";

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="m-0 text-sm text-ink-3">{data.application.companyName}</p>
        <h1
          ref={headingRef}
          tabIndex={-1}
          className="m-0 break-words text-3xl leading-tight outline-none sm:text-4xl"
        >
          Your application
        </h1>
      </div>

      <div ref={notice} tabIndex={-1} className="outline-none">
        {data.application.isClosed ? <ClosedNotice data={data} /> : null}
      </div>
      {withdrawError ? (
        <Alert severity="error" role="alert">
          {withdrawError}
        </Alert>
      ) : null}

      <Summary data={data} />
      <Timeline entries={data.timeline} />
      <SectionHost
        token={token}
        sections={data.sections}
        refresh={refresh}
        reasonOptions={data.reasonOptions}
      />

      {data.application.canWithdraw ? (
        <section
          aria-labelledby="status-withdraw-h"
          className="flex flex-col gap-2 border-t border-line pt-5"
        >
          <h2 id="status-withdraw-h" className="m-0 text-xl">
            Withdraw
          </h2>
          <p className="m-0 text-ink-2">
            No longer interested? You can withdraw this application at any time.
          </p>
          <div>
            <Button
              variant="outlined"
              color="error"
              size="medium"
              sx={{ minHeight: 44 }}
              onClick={() => void onWithdraw()}
              disabled={withdraw.isPending}
            >
              {withdraw.isPending ? "Withdrawing…" : "Withdraw application"}
            </Button>
          </div>
        </section>
      ) : null}
    </div>
  );
}

/** `/status/:token`: the candidate's only screen after applying (CONTRACTS 8.2). */
export default function StatusPage() {
  const { token = "" } = useParams();
  useQuietPage();
  const query = useStatus(token);

  if (query.isPending) return <LoadingScreen label="Loading your application…" />;

  if (query.isError) {
    const err = normalizeError(query.error);
    if (err.status === 401 && err.code === "OTP_REQUIRED") {
      return (
        <div className="flex flex-col gap-4">
          <h1 tabIndex={-1} className="m-0 text-3xl outline-none">
            Your application status
          </h1>
          <p className="m-0 text-ink-2">
            For your privacy we check it is you before showing your application.
          </p>
          <OtpStep purpose="status" token={token} onVerified={() => void query.refetch()} />
        </div>
      );
    }
    if (err.status === 404) {
      // One answer for every kind of miss: nothing says whether the link ever existed.
      return (
        <MessageScreen title="We could not find this page" standalone={false}>
          Check that you copied the whole link from your email.
        </MessageScreen>
      );
    }
    return (
      <MessageScreen
        title="We could not load your application"
        actions={
          <Button variant="contained" size="medium" onClick={() => void query.refetch()}>
            Try again
          </Button>
        }
      >
        Please try again in a little while.
      </MessageScreen>
    );
  }

  return <StatusBody token={token} data={query.data} refresh={() => void query.refetch()} />;
}
