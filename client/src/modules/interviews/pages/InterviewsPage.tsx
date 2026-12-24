import { ToggleButton, ToggleButtonGroup } from "@mui/material";
import { useMemo } from "react";
import { useSearchParams } from "react-router";
import { useMyPanelInterviewCount } from "@/api/hooks/interviews";
import { useCompany, useCurrentCompany } from "@/shared/auth";
import { PageHeader } from "@/shared/components/PageHeader";
import { todayIst } from "@/shared/utils/format";
import { InterviewsGrid } from "../components/InterviewsGrid";

type Scope = "all" | "panel";
type When = "all" | "today" | "upcoming";
const WHEN_LABEL: Record<When, string> = { today: "Today", upcoming: "Upcoming", all: "All dates" };

/**
 * Every interview the user may see, in one grid (the same grid sits on each job page). "My panels"
 * keeps the interviews on jobs where the user holds a panel seat: the default for someone whose only
 * role is panel member, and offered to anyone who sits on a panel. Today / Upcoming narrow it by date.
 */
export default function InterviewsPage() {
  const { slug: company } = useCompany();
  const current = useCurrentCompany();
  const [params, setParams] = useSearchParams();
  const seats = useMyPanelInterviewCount(company);
  const panelOnly = (current?.roles ?? []).every((r) => r === "panel_member");
  const hasSeat = panelOnly || (seats.data ?? 0) > 0;

  const rawScope = params.get("scope");
  const scope: Scope = !hasSeat
    ? "all"
    : rawScope === "all" || rawScope === "panel"
      ? rawScope
      : panelOnly
        ? "panel"
        : "all";
  const rawWhen = params.get("when");
  const when: When = rawWhen === "today" || rawWhen === "upcoming" ? rawWhen : "all";

  const fixedParams = useMemo(() => {
    const today = todayIst();
    return {
      ...(scope === "panel" ? { mine: "panel" } : {}),
      ...(when === "today" ? { startsAt_from: today, startsAt_to: today } : {}),
      ...(when === "upcoming" ? { startsAt_from: today } : {}),
    };
  }, [scope, when]);

  const setParam = (name: string, value: string | null, fallback: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === null || value === fallback) next.delete(name);
        else next.set(name, value);
        return next;
      },
      { replace: true },
    );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Interviews"
        subtitle="Scheduled interviews and whether each candidate has confirmed. Declined rows are red."
      />
      <div className="mb-2 flex flex-wrap items-center gap-3">
        {hasSeat ? (
          <ToggleButtonGroup
            size="small"
            exclusive
            value={scope}
            aria-label="Which interviews"
            onChange={(_e, value: Scope | null) =>
              value && setParam("scope", value, panelOnly ? "panel" : "all")
            }
          >
            <ToggleButton value="all">All interviews</ToggleButton>
            <ToggleButton value="panel">My panels</ToggleButton>
          </ToggleButtonGroup>
        ) : null}
        <ToggleButtonGroup
          size="small"
          exclusive
          value={when}
          aria-label="Which dates"
          onChange={(_e, value: When | null) => value && setParam("when", value, "all")}
        >
          {(["today", "upcoming", "all"] as const).map((w) => (
            <ToggleButton key={w} value={w}>
              {WHEN_LABEL[w]}
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
      </div>
      <div className="min-h-0 flex-1">
        <InterviewsGrid
          id={scope === "panel" ? "interviews-mine" : "interviews"}
          fixedParams={fixedParams}
        />
      </div>
    </div>
  );
}
