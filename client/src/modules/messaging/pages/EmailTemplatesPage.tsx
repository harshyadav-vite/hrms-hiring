import { useCallback, useRef } from "react";
import { useSearchParams } from "react-router";
import { useEmailTemplates } from "@/api/hooks/messages";
import { useCompany } from "@/shared/auth";
import { ToneChip } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { TemplateEditor } from "../components/TemplateEditor";

/** `/c/<co>/settings/email-templates` (J01): the ten candidate emails, editable per company. */
export default function EmailTemplatesPage() {
  const { slug } = useCompany();
  const list = useEmailTemplates(slug);
  const confirm = useConfirm();
  const [params, setParams] = useSearchParams();
  const dirty = useRef(false);
  const onDirtyChange = useCallback((value: boolean) => {
    dirty.current = value;
  }, []);

  const rows = list.data ?? [];
  const wanted = params.get("type");
  const selected =
    rows.find((r) => r.emailType === wanted)?.emailType ?? rows[0]?.emailType ?? null;

  const choose = async (emailType: string) => {
    if (emailType === selected) return;
    if (dirty.current) {
      const ok = await confirm({
        title: "Leave without saving?",
        body: "You have changes to this template that are not saved. They will be lost.",
        confirmLabel: "Discard changes",
        tone: "danger",
      });
      if (!ok) return;
      dirty.current = false;
    }
    setParams({ type: emailType }, { replace: true });
  };

  return (
    <div className="flex flex-col gap-3">
      <PageHeader
        title="Email templates"
        subtitle="The wording of the emails candidates receive. Each save adds a version; the latest is used."
      />
      {list.isLoading ? <p role="status">Loading templates…</p> : null}
      {list.isError ? <p role="alert">Could not load the templates.</p> : null}
      {rows.length > 0 ? (
        <div className="grid gap-4 md:grid-cols-[16rem_minmax(0,1fr)]">
          <nav aria-label="Email types">
            <ul className="m-0 flex list-none flex-col gap-1 p-0">
              {rows.map((r) => (
                <li key={r.emailType}>
                  <button
                    type="button"
                    aria-current={r.emailType === selected ? "true" : undefined}
                    onClick={() => void choose(r.emailType)}
                    className={`flex w-full flex-col items-start gap-0.5 rounded border px-3 py-2 text-left text-sm ${
                      r.emailType === selected
                        ? "border-brand bg-surface-2"
                        : "border-line bg-white hover:bg-surface-2"
                    }`}
                  >
                    <span className="font-semibold">{r.label}</span>
                    <span className="flex items-center gap-2 text-xs text-ink-3">
                      {r.customised ? (
                        <ToneChip tone="success" label={`Version ${String(r.version)}`} />
                      ) : (
                        <ToneChip tone="neutral" label="Not saved yet" />
                      )}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <div>
            {selected ? (
              <TemplateEditor
                key={selected}
                company={slug}
                emailType={selected}
                onDirtyChange={onDirtyChange}
              />
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
