import { Alert, Button, Checkbox, FormControlLabel, OutlinedInput } from "@mui/material";
import { useId, useState } from "react";
import { useWizardUsers } from "@/api/hooks/adminCompanies";
import { ROLE_OPTIONS } from "@/api/hooks/users";
import { FieldShell } from "@/shared/components/fields";
import { useDebounce } from "@/shared/hooks/useDebounce";
import type { PersonChoice } from "./model";

const HR_ADMIN_ROLE = "hr_admin";

interface Props {
  people: PersonChoice[];
  onPeople(next: PersonChoice[]): void;
  errors: string[];
}

/** Step 4: existing people and the role(s) each gets in the new company (several roles allowed). */
export function PeopleStep({ people, onPeople, errors }: Props) {
  const searchId = useId();
  const [text, setText] = useState("");
  const search = useDebounce(text.trim(), 300);
  const found = useWizardUsers(search, true);
  const chosen = new Set(people.map((p) => p.userId));
  // Advisory only (the server sends the same NO_HR_ADMIN warning); it never gates anything.
  const hasHrAdmin = people.some((p) => p.roles.filter((r) => r === HR_ADMIN_ROLE).length > 0);

  const toggleRole = (userId: string, role: string, on: boolean) =>
    onPeople(
      people.map((p) =>
        p.userId === userId
          ? { ...p, roles: on ? [...p.roles, role] : p.roles.filter((r) => r !== role) }
          : p,
      ),
    );

  return (
    <div className="flex flex-col gap-4">
      {errors.length > 0 ? (
        <Alert severity="error" role="alert">
          <ul className="m-0 pl-5">
            {errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </Alert>
      ) : null}
      <p className="m-0 text-sm text-ink-2">
        Give existing people access to the new company. Technical administrators can open every
        company without being added. To add someone who has no account yet, create them on the Users
        screen first (you can also add people to the company there later).
      </p>
      <FieldShell label="Find a person" id={searchId} hint="Search by name, email or employee ID.">
        {(a11y) => (
          <OutlinedInput
            id={a11y.id}
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            fullWidth
            autoComplete="off"
            inputProps={{ "aria-describedby": a11y["aria-describedby"] }}
          />
        )}
      </FieldShell>
      <div aria-live="polite" className="text-xs text-ink-3">
        {found.isFetching ? "Searching…" : `${found.data?.length ?? 0} people found.`}
      </div>
      <ul className="m-0 flex list-none flex-col gap-1 p-0" aria-label="Search results">
        {(found.data ?? []).map((u) => (
          <li key={u.id} className="flex items-center justify-between gap-2 text-sm">
            <span>
              {u.fullName} <span className="text-ink-3">{u.email}</span>
            </span>
            <Button
              size="small"
              disabled={chosen.has(u.id)}
              aria-label={chosen.has(u.id) ? `${u.fullName} is already added` : `Add ${u.fullName}`}
              onClick={() =>
                onPeople([
                  ...people,
                  { userId: u.id, fullName: u.fullName, email: u.email, roles: [] },
                ])
              }
            >
              {chosen.has(u.id) ? "Added" : "Add"}
            </Button>
          </li>
        ))}
      </ul>
      <section aria-label="People who will be added" className="flex flex-col gap-3">
        <h3 className="m-0 text-sm font-semibold text-ink-1">People to add ({people.length})</h3>
        {people.length === 0 ? (
          <p className="m-0 text-sm text-ink-3">No one yet. You can add people later.</p>
        ) : null}
        {people.map((p) => (
          <fieldset
            key={p.userId}
            className="m-0 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-ui border border-line p-2"
          >
            <legend className="px-1 text-sm font-medium text-ink-1">Roles for {p.fullName}</legend>
            {ROLE_OPTIONS.map((role) => (
              <FormControlLabel
                key={role.value}
                label={role.label}
                control={
                  <Checkbox
                    size="small"
                    checked={p.roles.filter((r) => r === role.value).length > 0}
                    onChange={(_, on) => toggleRole(p.userId, role.value, on)}
                  />
                }
              />
            ))}
            <Button
              size="small"
              color="inherit"
              onClick={() => onPeople(people.filter((x) => x.userId !== p.userId))}
              aria-label={`Remove ${p.fullName}`}
            >
              Remove
            </Button>
          </fieldset>
        ))}
      </section>
      {!hasHrAdmin ? (
        <Alert severity="warning" role="status">
          No HR admin is chosen. We recommend at least one, but you can create the company without.
        </Alert>
      ) : null}
    </div>
  );
}
