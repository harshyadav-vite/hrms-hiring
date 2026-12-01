import { Checkbox, FormControlLabel, Radio } from "@mui/material";
import { useId } from "react";
import { ROLE_OPTIONS, useCompanyDepartments } from "@/api/hooks/users";
import {
  setDefault,
  toggleCompany,
  toggleDepartment,
  toggleRole,
  type Access,
} from "./accessModel";

export interface AccessCompany {
  slug: string;
  code: string;
  name: string;
}

interface Props {
  /** Every company the administrator may grant (from `/me` for a technical admin). */
  companies: AccessCompany[];
  value: Access;
  onChange(next: Access): void;
  /** Messages to show under the editor (validation and server answers). */
  errors?: string[];
}

function DepartmentChoices({
  company,
  chosen,
  onToggle,
}: {
  company: AccessCompany;
  chosen: string[];
  onToggle(id: string): void;
}) {
  // Loaded only once the company is ticked; an unavailable list reads as "No departments".
  const departments = useCompanyDepartments(company.slug, true);
  const items = departments.data ?? [];
  return (
    <fieldset className="m-0 min-w-0 border-0 p-0">
      <legend className="text-xs font-semibold text-ink-3">Departments for {company.code}</legend>
      {departments.isLoading ? (
        <p role="status" className="m-0 text-xs text-ink-3">
          Loading departments…
        </p>
      ) : items.length === 0 ? (
        <p className="m-0 text-xs text-ink-3">No departments</p>
      ) : (
        <div className="flex flex-wrap gap-x-3">
          {items.map((d) => (
            <FormControlLabel
              key={d.id}
              label={`${d.name} (${d.code})`}
              control={
                <Checkbox
                  size="small"
                  checked={new Set(chosen).has(d.id)}
                  onChange={() => onToggle(d.id)}
                />
              }
            />
          ))}
        </div>
      )}
    </fieldset>
  );
}

/**
 * One row per company: a tick, the roles (several allowed, E07), the departments (for hiring managers,
 * E05) and a radio that picks the default company. Everything is controlled; `accessModel` holds the
 * rules and builds the request body.
 */
export function CompanyAccessEditor({ companies, value, onChange, errors = [] }: Props) {
  const groupName = useId();
  const byslug = new Map(value.map((a) => [a.slug, a]));
  return (
    <fieldset
      className="m-0 flex min-w-0 flex-col gap-2 border-0 p-0"
      aria-describedby={`${groupName}-hint`}
    >
      <legend className="mb-1 text-sm font-semibold text-ink-1">Company access</legend>
      <p id={`${groupName}-hint`} className="m-0 text-xs text-ink-3">
        Tick each company this person may work in, pick their roles there, and choose one default
        company.
      </p>
      {companies.length === 0 ? (
        <p className="m-0 text-ink-3">There are no companies yet.</p>
      ) : null}
      {companies.map((company) => {
        const row = byslug.get(company.slug);
        return (
          <div
            key={company.slug}
            className="flex flex-col gap-1 rounded-ui border border-line p-2"
            data-testid={`access-${company.slug}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <FormControlLabel
                label={`${company.code} · ${company.name}`}
                control={
                  <Checkbox
                    checked={Boolean(row)}
                    onChange={() => onChange(toggleCompany(value, company.slug))}
                    slotProps={{ input: { "aria-label": `Access to ${company.code}` } }}
                  />
                }
              />
              {row ? (
                <FormControlLabel
                  label="Default"
                  control={
                    <Radio
                      name={`${groupName}-default`}
                      checked={row.isDefault}
                      onChange={() => onChange(setDefault(value, company.slug))}
                      slotProps={{
                        input: { "aria-label": `Make ${company.code} the default company` },
                      }}
                    />
                  }
                />
              ) : null}
            </div>
            {row ? (
              <>
                <fieldset className="m-0 min-w-0 border-0 p-0">
                  <legend className="text-xs font-semibold text-ink-3">
                    Roles for {company.code}
                  </legend>
                  <div className="flex flex-wrap gap-x-3">
                    {ROLE_OPTIONS.map((role) => (
                      <FormControlLabel
                        key={role.value}
                        label={role.label}
                        control={
                          <Checkbox
                            size="small"
                            checked={new Set(row.roles).has(role.value)}
                            onChange={() => onChange(toggleRole(value, company.slug, role.value))}
                            slotProps={{
                              input: { "aria-label": `${role.label} in ${company.code}` },
                            }}
                          />
                        }
                      />
                    ))}
                  </div>
                </fieldset>
                <DepartmentChoices
                  company={company}
                  chosen={row.departmentIds}
                  onToggle={(id) => onChange(toggleDepartment(value, company.slug, id))}
                />
              </>
            ) : null}
          </div>
        );
      })}
      {errors.map((message) => (
        <p key={message} role="alert" className="m-0 text-sm text-danger">
          {message}
        </p>
      ))}
    </fieldset>
  );
}
