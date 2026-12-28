import type { ReactNode } from "react";

export interface FieldGroupProps {
  title: string;
  /** One plain sentence under the title, when the group needs explaining. */
  description?: string;
  /** 2 (default) puts fields side by side from the medium breakpoint; 1 stacks them. */
  columns?: 1 | 2;
  children: ReactNode;
}

/**
 * A titled group of fields inside a form, so a long form reads in parts ("Role", "Salary"). A
 * fieldset with a legend, so screen readers announce the group name with each field.
 */
export function FieldGroup({ title, description, columns = 2, children }: FieldGroupProps) {
  return (
    <fieldset className="m-0 flex min-w-0 flex-col gap-3 border-0 p-0">
      <legend className="mb-2 p-0 text-h3 font-semibold text-ink-1">{title}</legend>
      {description ? <p className="-mt-2 mb-0 text-sm text-ink-3">{description}</p> : null}
      <div
        className={columns === 2 ? "grid grid-cols-1 gap-3 md:grid-cols-2" : "flex flex-col gap-3"}
      >
        {children}
      </div>
    </fieldset>
  );
}
