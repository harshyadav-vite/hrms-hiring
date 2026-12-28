import { Alert, Button, FormControlLabel, Switch } from "@mui/material";
import { useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  MASTER_LIMITS,
  useAddSkills,
  type AddSkillsResult,
  type UnlistedSkills as UnlistedData,
} from "@/api/hooks/masterLists";
import { useConfirm } from "@/shared/components/confirm/ConfirmProvider";
import { formatDate } from "@/shared/utils/format";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * "Skills used on jobs are not in the list yet": the banner, the toggle and the table of unlisted
 * names. HR admins (`canManage`) see the names and can add them; everyone else sees only the count.
 */
export function UnlistedSkillsBanner({
  data,
  canManage,
  showing,
  onToggle,
}: {
  data: UnlistedData | undefined;
  canManage: boolean;
  showing: boolean;
  onToggle(next: boolean): void;
}) {
  if (!data || data.count === 0) return null;
  const text = `${plural(data.count, "skill", "skills")} used on jobs ${
    data.count === 1 ? "is" : "are"
  } not in the list yet`;
  return (
    <Alert severity="info" role="status" className="mb-3" icon={false}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <strong>{text}</strong>
          <p className="m-0 text-sm">
            {canManage
              ? "They stay on those jobs. Add them to the list to offer them as suggestions."
              : "An HR admin can add them to the list."}
          </p>
        </div>
        {canManage ? (
          <FormControlLabel
            label="Not in the list"
            labelPlacement="start"
            control={
              <Switch size="small" checked={showing} onChange={(e) => onToggle(e.target.checked)} />
            }
          />
        ) : null}
      </div>
    </Alert>
  );
}

export function UnlistedSkillsTable({ company, data }: { company: string; data: UnlistedData }) {
  const add = useAddSkills(company);
  const confirm = useConfirm();
  const [busy, setBusy] = useState<string | null>(null);

  const summarise = (r: AddSkillsResult) => {
    const added = r.created + r.reactivated;
    const parts = [
      added > 0
        ? `Added ${plural(added, "skill", "skills")} to the list`
        : r.invalid === 0
          ? "Nothing to add: those skills are already in the list"
          : "",
      r.invalid > 0
        ? `${plural(r.invalid, "name was", "names were")} not added (blank or over ${MASTER_LIMITS.skillName} characters)`
        : "",
    ].filter(Boolean);
    return parts.join(". ");
  };

  const addOne = async (name: string) => {
    setBusy(name);
    try {
      const r = await add.mutateAsync({ names: [name] });
      (r.invalid > 0 ? toast.warning : toast.success)(summarise(r));
    } catch (e) {
      toastApiError(e, "Could not add the skill");
    } finally {
      setBusy(null);
    }
  };

  const addAll = async () => {
    const names = data.results.map((r) => r.name);
    const ok = await confirm({
      title: "Add all skills",
      body: `Add ${plural(names.length, "skill", "skills")} to the list? Jobs keep their skills either way.`,
      confirmLabel: "Add all",
    });
    if (!ok) return;
    setBusy("*");
    let added = 0;
    let invalid = 0;
    try {
      for (let i = 0; i < names.length; i += MASTER_LIMITS.bulkSkills) {
        const r = await add.mutateAsync({ names: names.slice(i, i + MASTER_LIMITS.bulkSkills) });
        added += r.created + r.reactivated;
        invalid += r.invalid;
      }
      (invalid > 0 ? toast.warning : toast.success)(
        summarise({ created: added, reactivated: 0, exists: 0, invalid, results: [] }),
      );
    } catch (e) {
      toastApiError(
        e,
        added > 0 ? `Added ${added} skills, then it stopped` : "Could not add the skills",
      );
    } finally {
      setBusy(null);
    }
  };

  if (data.results.length === 0)
    return <p className="m-0 text-ink-3">Every skill used on jobs is already in the list.</p>;
  return (
    <section aria-label="Skills not in the list">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="m-0 text-sm text-ink-3">
          {data.truncated || data.count > data.results.length
            ? `Showing the ${data.results.length} most used of ${data.count}. Add these, then reload for the rest.`
            : `${plural(data.results.length, "skill", "skills")}, most used first.`}
        </p>
        <Button
          variant="contained"
          size="small"
          disabled={busy !== null}
          onClick={() => void addAll()}
        >
          {busy === "*" ? "Adding…" : "Add all"}
        </Button>
      </div>
      <div className="overflow-x-auto rounded border border-line">
        <table className="w-full border-collapse text-left">
          <caption className="sr-only">Skills used on jobs that are not in the list</caption>
          <thead className="bg-surface-2">
            <tr>
              <th scope="col" className="px-3 py-2">
                Skill
              </th>
              <th scope="col" className="px-3 py-2">
                Jobs
              </th>
              <th scope="col" className="px-3 py-2">
                Last used
              </th>
              <th scope="col" className="px-3 py-2">
                <span className="sr-only">Action</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.results.map((r) => (
              <tr key={r.name} className="border-t border-line">
                <td className="px-3 py-1.5">{r.name}</td>
                <td className="px-3 py-1.5">{r.jobs}</td>
                <td className="px-3 py-1.5">{formatDate(r.lastUsedAt)}</td>
                <td className="px-3 py-1.5 text-right">
                  <Button
                    size="small"
                    variant="outlined"
                    disabled={busy !== null}
                    aria-label={`Add to list: ${r.name}`}
                    onClick={() => void addOne(r.name)}
                  >
                    {busy === r.name ? "Adding…" : "Add to list"}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
