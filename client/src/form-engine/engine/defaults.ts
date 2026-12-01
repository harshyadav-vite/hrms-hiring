import type { FormSchema } from "../schema";

/**
 * The default application form: only the locked default block (F13). `declarationText` is the label
 * of the declaration checkbox (AS-05). Twin of `default_application_schema` on the server; a test
 * checks both equal the first schema vector.
 */
export function defaultApplicationSchema(declarationText: string): FormSchema {
  return {
    schemaVersion: 1,
    kind: "application",
    settings: { layout: "single" },
    sections: [
      {
        id: "sdefault",
        title: "Your details",
        items: [
          {
            id: "qfullname",
            type: "short_text",
            label: "Full name",
            required: true,
            pii: "pii",
            system: "full_name",
            locked: true,
            validation: { maxLength: 200 },
          },
          {
            id: "qemail",
            type: "short_text",
            label: "Email address",
            help: "Verified by a one-time code",
            required: true,
            pii: "pii",
            system: "email",
            locked: true,
            validation: { format: "email" },
          },
          {
            id: "qphone",
            type: "short_text",
            label: "Phone number",
            help: "10 digits for India, or start with + and the country code",
            required: true,
            pii: "pii",
            system: "phone",
            locked: true,
          },
          {
            id: "qresume",
            type: "file",
            label: "Resume",
            help: "PDF only, up to 5 MB",
            required: true,
            pii: "pii",
            system: "resume",
            locked: true,
            validation: { accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 },
          },
          {
            id: "qdeclaration",
            type: "yes_no",
            label: declarationText,
            required: true,
            pii: "none",
            system: "declaration",
            locked: true,
            validation: { mustBeTrue: true },
          },
        ],
      },
    ],
  };
}
