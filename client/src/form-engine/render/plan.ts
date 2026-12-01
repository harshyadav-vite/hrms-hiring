import type { FormSchema, Question } from "../schema";

export interface Step {
  id: string;
  title: string;
  description?: string | undefined;
  /** Visible questions of this step in display order. */
  questions: Question[];
}

/**
 * The visible sections as steps (stepper) or blocks (single page). In apply and preview mode the
 * resume comes first in the default block and the declaration moves to the end of the last step, so
 * the consent sits next to the submit button (plan "Applying"); other modes keep schema order.
 */
export function buildSteps(
  schema: FormSchema,
  visibleQuestions: Set<string>,
  visibleSections: Set<string>,
  applyOrder: boolean,
): Step[] {
  const steps: Step[] = [];
  let declaration: Question | null = null;
  for (const section of schema.sections) {
    if (!visibleSections.has(section.id)) continue;
    let questions = section.items.filter((q) => visibleQuestions.has(q.id));
    if (applyOrder && section.id === "sdefault") {
      const resume = questions.find((q) => q.system === "resume");
      const decl = questions.find((q) => q.system === "declaration");
      if (decl) declaration = decl;
      questions = [
        ...(resume ? [resume] : []),
        ...questions.filter((q) => q !== resume && q !== decl),
      ];
    }
    if (questions.length === 0) continue;
    steps.push({
      id: section.id,
      title: section.title,
      description: section.description,
      questions,
    });
  }
  if (declaration) {
    const last = steps[steps.length - 1];
    if (last) last.questions = [...last.questions, declaration];
    else steps.push({ id: "sdefault", title: "Declaration", questions: [declaration] });
  }
  return steps;
}
