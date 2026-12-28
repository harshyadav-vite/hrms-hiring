import { useId, useState, type ReactNode } from "react";
import { Icon } from "@/shared/components/feedback/Icon";

export interface SectionCardProps {
  title: string;
  /** One plain sentence under the title. */
  description?: string;
  /** Heading level of the title. Default 2 (the page title is the h1). */
  headingLevel?: 2 | 3 | 4;
  /** Buttons on the right of the title row. */
  actions?: ReactNode;
  /** The title becomes a button that shows or hides the content. */
  collapsible?: boolean;
  /** Only with `collapsible`. Default open. */
  defaultOpen?: boolean;
  children: ReactNode;
  className?: string;
}

const HEADING_TEXT = { 2: "text-h2", 3: "text-h3", 4: "text-h3" } as const;

/**
 * A titled card: 8 px radius, one heading scale. Long forms and detail pages are built from these.
 * A collapsed body is hidden but stays mounted, so a form inside keeps what was typed.
 */
export function SectionCard({
  title,
  description,
  headingLevel = 2,
  actions,
  collapsible = false,
  defaultOpen = true,
  children,
  className,
}: SectionCardProps) {
  const [open, setOpen] = useState(defaultOpen);
  const uid = useId();
  const titleId = `${uid}-title`;
  const bodyId = `${uid}-body`;
  const expanded = !collapsible || open;
  const Heading = `h${headingLevel}` as const;

  const headingContent = collapsible ? (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={bodyId}
      onClick={() => setOpen((v) => !v)}
      className="-ml-1 inline-flex cursor-pointer items-center gap-1 rounded-ui border-0 bg-transparent px-1 py-0.5 text-left font-[inherit] text-[length:inherit] font-semibold text-ink-1 hover:bg-primary-50"
    >
      <Icon name={open ? "ChevronDown" : "ChevronRight"} size={16} decorative />
      {title}
    </button>
  ) : (
    title
  );

  return (
    <section
      aria-labelledby={titleId}
      className={`rounded-card border border-line bg-surface ${className ?? ""}`.trim()}
    >
      <header className="flex flex-wrap items-start justify-between gap-2 px-4 pt-3">
        <div className="min-w-0">
          <Heading
            id={titleId}
            className={`m-0 ${HEADING_TEXT[headingLevel]} font-semibold text-ink-1`}
          >
            {headingContent}
          </Heading>
          {description ? <p className="m-0 mt-0.5 text-ink-3">{description}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </header>
      <div id={bodyId} hidden={!expanded} className="px-4 pb-4 pt-3">
        {children}
      </div>
    </section>
  );
}
