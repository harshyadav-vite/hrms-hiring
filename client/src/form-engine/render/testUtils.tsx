import { useState } from "react";
import { renderWithProviders } from "@/test/render";
import { defaultApplicationSchema } from "../engine/defaults";
import type { AnswerMap, FormSchema, Question } from "../schema";
import { FormRenderer, type FormRendererProps } from "./FormRenderer";

/** Test helpers for the renderer: schema builders and a controlled host that records onChange. */
export const DECL = "I declare that the information I have given is true.";
export const YN = [
  { id: "oyes0001", label: "Yes" },
  { id: "ono00001", label: "No" },
  { id: "omaybe01", label: "Maybe" },
];
export const RESUME = [{ uploadId: "u1", filename: "cv.pdf", sizeBytes: 100 }];

export const q = (p: Partial<Question> & Pick<Question, "id" | "type">): Question => ({
  label: `Question ${p.id}`,
  required: false,
  pii: "none",
  ...p,
});

export function schemaWith(items: Question[], extra: Partial<FormSchema> = {}): FormSchema {
  const base = defaultApplicationSchema(DECL);
  return {
    ...base,
    ...extra,
    sections: [...base.sections, { id: "sextra01", title: "More about you", items }],
  };
}

export const everyType: Question[] = [
  q({
    id: "qshort01",
    type: "short_text",
    label: "Short answer",
    required: true,
    help: "Your nickname",
  }),
  q({ id: "qpara001", type: "paragraph", label: "Paragraph" }),
  q({
    id: "qmulti01",
    type: "multiple_choice",
    label: "Multiple choice",
    options: YN,
    allowOther: true,
  }),
  q({ id: "qchecks1", type: "checkboxes", label: "Checkboxes", options: YN }),
  q({ id: "qdrop001", type: "dropdown", label: "Dropdown", options: YN }),
  q({ id: "qyesno01", type: "yes_no", label: "Yes or no" }),
  q({ id: "qnumber1", type: "number", label: "Number" }),
  q({ id: "qdate001", type: "date", label: "Date" }),
  q({
    id: "qscale01",
    type: "linear_scale",
    label: "Scale",
    validation: { scaleMax: 5, minLabel: "Low", maxLabel: "High" },
  }),
  q({ id: "qlink001", type: "link", label: "Link", validation: { domainHint: "linkedin.com" } }),
  q({ id: "qcomp001", type: "compensation", label: "Expected pay", pii: "sensitive_pii" }),
];

export type HostProps = Partial<FormRendererProps> & { initial?: AnswerMap; schema: FormSchema };

export const harness: { last: AnswerMap; calls: AnswerMap[] } = { last: {}, calls: [] };

/** Controlled host: keeps the value, records every onChange payload in `harness`. */
function Host({ initial = {}, schema, ...rest }: HostProps) {
  const [value, setValue] = useState<AnswerMap>(initial);
  return (
    <FormRenderer
      mode="apply"
      {...rest}
      schema={schema}
      value={value}
      onChange={(next) => {
        harness.last = next;
        harness.calls.push(next);
        setValue(next);
      }}
    />
  );
}

export function setup(props: HostProps) {
  harness.last = props.initial ?? {};
  harness.calls = [];
  return renderWithProviders(<Host {...props} />);
}
