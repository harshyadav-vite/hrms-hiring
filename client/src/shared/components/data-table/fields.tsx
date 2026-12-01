import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";

// Tiny labelled controls for the grid's popovers: the label wraps the control and points at it by id,
// so assistive tech and the lint rules both see the association.

type InputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "id">;

export function LabeledInput({ label, ...rest }: InputProps & { label: ReactNode }) {
  const id = useId();
  return (
    <label htmlFor={id}>
      {label}
      <input id={id} {...rest} />
    </label>
  );
}

export function LabeledSelect({
  label,
  children,
  ...rest
}: Omit<SelectHTMLAttributes<HTMLSelectElement>, "id"> & { label: ReactNode }) {
  const id = useId();
  return (
    <label htmlFor={id}>
      {label}
      <select id={id} {...rest}>
        {children}
      </select>
    </label>
  );
}

/** A checkbox or radio with its text on the right. */
export function ChoiceRow({ children, ...rest }: InputProps & { children: ReactNode }) {
  const id = useId();
  return (
    <label htmlFor={id} className="dt-choice">
      <input id={id} {...rest} />
      <span>{children}</span>
    </label>
  );
}
