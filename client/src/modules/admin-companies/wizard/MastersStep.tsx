import { Alert, Button, Checkbox, FormControlLabel } from "@mui/material";
import { useState } from "react";
import type { AdminCompany, MasterMode } from "@/api/hooks/adminCompanies";
import { PlainSelect, type PlainOption } from "./PlainSelect";
import { MASTER_ROWS, type CopyChoice, type MasterChoices, type TemplateChoices } from "./model";

interface Props {
  companies: AdminCompany[];
  loading: boolean;
  masters: MasterChoices;
  onMasters(next: MasterChoices): void;
  templates: TemplateChoices;
  onTemplates(next: TemplateChoices): void;
  /** Messages from the last Next / Create attempt. */
  errors: string[];
}

const MODE_LABEL: Record<MasterMode, string> = {
  empty: "Start empty",
  copy: "Copy from a company",
  standard: "Standard set",
};

const TEMPLATE_ROWS: Array<{
  key: keyof TemplateChoices;
  title: string;
  otherwise: string;
}> = [
  {
    key: "stages",
    title: "Pipeline stages and stage templates",
    otherwise: "Not copied (core stages only)",
  },
  {
    key: "emailTemplates",
    title: "Email templates",
    otherwise: "The standard set of 10 templates",
  },
  { key: "offerTemplates", title: "Offer letter templates", otherwise: "A fresh draft template" },
];

/** Step 3: per master list empty / copy / standard, and which other defaults to copy. */
export function MastersStep(props: Props) {
  const { companies, loading, masters, templates } = props;
  const [bulkSource, setBulkSource] = useState("");
  const sources: PlainOption[] = companies.map((c) => ({
    value: c.slug,
    label: `${c.code} · ${c.name}${c.status === "inactive" ? " (inactive)" : ""}`,
  }));

  const setMaster = (kind: string, patch: Partial<{ mode: MasterMode; source: string }>) => {
    const current = masters[kind] ?? { mode: "empty" as MasterMode, source: "" };
    props.onMasters({ ...masters, [kind]: { ...current, ...patch } });
  };
  const setTemplate = (key: keyof TemplateChoices, patch: Partial<CopyChoice>) =>
    props.onTemplates({ ...templates, [key]: { ...templates[key], ...patch } });

  const copyAll = () => {
    if (!bulkSource) return;
    props.onMasters(
      Object.fromEntries(
        MASTER_ROWS.map((r) => [r.kind, { mode: "copy" as MasterMode, source: bulkSource }]),
      ),
    );
    props.onTemplates({
      stages: { copy: true, source: bulkSource },
      emailTemplates: { copy: true, source: bulkSource },
      offerTemplates: { copy: true, source: bulkSource },
    });
  };

  return (
    <div className="flex flex-col gap-4">
      {props.errors.length > 0 ? (
        <Alert severity="error" role="alert">
          <ul className="m-0 pl-5">
            {props.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </Alert>
      ) : null}
      <p className="m-0 text-sm text-ink-2">
        Choose what the new company starts with. Copying takes the active rows only, as new rows
        owned by the new company; nothing is shared afterwards. The Excel import on each Masters
        screen stays available for adding more later.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <PlainSelect
          label="Copy everything from"
          value={bulkSource}
          onChange={setBulkSource}
          options={sources}
          placeholder="Choose a company"
          disabled={loading}
          className="flex min-w-60 flex-col gap-1"
        />
        <Button variant="outlined" onClick={copyAll} disabled={!bulkSource}>
          Apply to every row below
        </Button>
      </div>
      <fieldset className="m-0 flex flex-col gap-3 border-0 p-0">
        <legend className="mb-1 p-0 text-sm font-semibold text-ink-1">Master lists</legend>
        {MASTER_ROWS.map((row) => {
          const choice = masters[row.kind] ?? { mode: row.defaultMode, source: "" };
          const modes: MasterMode[] = row.standard
            ? ["empty", "copy", "standard"]
            : ["empty", "copy"];
          const missingSource = choice.mode === "copy" && !choice.source;
          return (
            <div key={row.kind} className="grid items-start gap-2 sm:grid-cols-2">
              <PlainSelect
                label={row.title}
                value={choice.mode}
                onChange={(v) => setMaster(row.kind, { mode: v as MasterMode })}
                options={modes.map((m) => ({ value: m, label: MODE_LABEL[m] }))}
              />
              {choice.mode === "copy" ? (
                <PlainSelect
                  label={`Copy ${row.title.toLowerCase()} from`}
                  value={choice.source}
                  onChange={(v) => setMaster(row.kind, { source: v })}
                  options={sources}
                  placeholder="Choose a company"
                  required
                  error={missingSource && props.errors.length > 0 ? "Choose a company." : undefined}
                />
              ) : null}
            </div>
          );
        })}
      </fieldset>
      <fieldset className="m-0 flex flex-col gap-3 border-0 p-0">
        <legend className="mb-1 p-0 text-sm font-semibold text-ink-1">Stages and templates</legend>
        {TEMPLATE_ROWS.map((row) => {
          const choice = templates[row.key];
          return (
            <div key={row.key} className="grid items-start gap-2 sm:grid-cols-2">
              <div>
                <FormControlLabel
                  label={`Copy ${row.title.toLowerCase()} from a company`}
                  control={
                    <Checkbox
                      checked={choice.copy}
                      onChange={(_, checked) => setTemplate(row.key, { copy: checked })}
                    />
                  }
                />
                <p className="m-0 pl-8 text-xs text-ink-3">
                  {choice.copy
                    ? "Copied as that company edited them."
                    : `Otherwise: ${row.otherwise}.`}
                </p>
              </div>
              {choice.copy ? (
                <PlainSelect
                  label={`Source company for ${row.title.toLowerCase()}`}
                  value={choice.source}
                  onChange={(v) => setTemplate(row.key, { source: v })}
                  options={sources}
                  placeholder="Choose a company"
                  required
                  error={
                    !choice.source && props.errors.length > 0 ? "Choose a company." : undefined
                  }
                />
              ) : null}
            </div>
          );
        })}
      </fieldset>
    </div>
  );
}
