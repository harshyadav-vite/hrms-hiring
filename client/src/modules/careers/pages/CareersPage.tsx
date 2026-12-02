import { Alert, Button } from "@mui/material";
import { useState } from "react";
import { useParams, useSearchParams } from "react-router";
import { normalizeError } from "@/api/errors";
import { usePublicJobs, type JobFilters } from "@/api/hooks/careers";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback/Screens";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { useCompanyBranding } from "@/shared/public";
import { FilterBar, type FilterValues } from "../components/FilterBar";
import { JobCard } from "../components/JobCard";

const FILTER_NAMES = ["department", "location", "employmentType"] as const;

/** `/careers/:company`: open jobs with search and filters. Filters live in the URL, so a filtered
 * list can be shared; the search text stays in the page (AS-42: search text is never in a URL). */
export default function CareersPage() {
  const { company = "" } = useParams();
  const companyQuery = useCompanyBranding(company);
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const debounced = useDebounce(search.trim(), 300);

  const values: FilterValues = {
    department: params.get("department") ?? "",
    location: params.get("location") ?? "",
    employmentType: params.get("employmentType") ?? "",
  };
  const filters: JobFilters = { ...values, search: debounced };
  const jobs = usePublicJobs(company, filters);

  const anyFilter = FILTER_NAMES.some((name) => values[name]) || search.trim() !== "";
  const setFilter = (name: keyof FilterValues, value: string) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(name, value);
        else next.delete(name);
        return next;
      },
      { replace: true },
    );
  };
  const clearAll = () => {
    setSearch("");
    setParams(new URLSearchParams(), { replace: true });
  };

  if (companyQuery.isPending) return <LoadingScreen label="Loading careers…" />;
  if (companyQuery.isError) {
    const notFound = normalizeError(companyQuery.error).status === 404;
    return (
      <MessageScreen title={notFound ? "Careers page not found" : "We could not load this page"}>
        {notFound
          ? "Check the web address, or ask the company for the correct link."
          : "Please try again in a little while."}
      </MessageScreen>
    );
  }

  const name = companyQuery.data.name;
  const firstPage = jobs.data?.pages[0];
  const rows = jobs.data?.pages.flatMap((p) => p.results) ?? [];
  const count = firstPage?.count ?? 0;
  const facets = firstPage?.facets;
  const hasFacets = Boolean(
    facets &&
    (facets.departments.length || facets.locations.length || facets.employmentTypes.length),
  );
  const nothingOpen = !jobs.isPending && !jobs.isError && count === 0 && !anyFilter;

  return (
    <div className="text-base">
      <h1 className="m-0 mb-1 text-3xl leading-tight sm:text-4xl">Careers at {name}</h1>
      <p className="m-0 mb-4 text-ink-2">
        {nothingOpen
          ? "Thank you for your interest."
          : "Find a role that suits you, then apply online in a few minutes."}
      </p>

      {nothingOpen ? null : (
        <FilterBar
          search={search}
          onSearch={setSearch}
          values={values}
          onChange={setFilter}
          facets={hasFacets ? facets : undefined}
          onClear={anyFilter ? clearAll : undefined}
        />
      )}

      {jobs.isPending ? <LoadingScreen label="Loading jobs…" /> : null}

      {jobs.isError ? (
        <Alert
          severity="error"
          role="alert"
          action={
            anyFilter ? (
              <Button color="inherit" onClick={clearAll}>
                Clear filters
              </Button>
            ) : (
              <Button color="inherit" onClick={() => void jobs.refetch()}>
                Try again
              </Button>
            )
          }
        >
          {normalizeError(jobs.error).status === 400
            ? "Some of the filters in this link are not valid."
            : "We could not load the jobs. Please try again."}
        </Alert>
      ) : null}

      {jobs.data ? (
        <>
          <p role="status" className="m-0 mb-3 text-ink-2">
            {count === 0
              ? ""
              : `${count} ${count === 1 ? "job" : "jobs"}${anyFilter ? " match" : " open"}`}
          </p>
          {rows.length > 0 ? (
            <ul className="m-0 flex list-none flex-col gap-3 p-0" aria-label="Open jobs">
              {rows.map((job) => (
                <JobCard key={job.id} company={company} job={job} />
              ))}
            </ul>
          ) : (
            <div className="rounded-lg border border-line bg-surface p-6 text-center" role="status">
              <p className="m-0 mb-1 text-xl font-semibold text-ink-1">
                {anyFilter ? "No jobs match your search" : "No open positions right now"}
              </p>
              <p className="m-0 text-ink-2">
                {anyFilter
                  ? "Try different words, or clear the filters to see every job."
                  : "Please check back soon."}
              </p>
              {anyFilter ? (
                <Button className="mt-3" variant="contained" size="medium" onClick={clearAll}>
                  Clear search and filters
                </Button>
              ) : null}
            </div>
          )}
          {jobs.hasNextPage ? (
            <div className="mt-4 text-center">
              <Button
                variant="outlined"
                size="medium"
                disabled={jobs.isFetchingNextPage}
                onClick={() => void jobs.fetchNextPage()}
              >
                {jobs.isFetchingNextPage ? "Loading…" : "Show more jobs"}
              </Button>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
