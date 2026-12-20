import { z } from "zod";

export const FONT_OPTIONS = [
  "Cormorant Garamond",
  "Inter",
  "Playfair Display",
  "Merriweather",
  "Lato",
  "Roboto",
  "Open Sans",
  "Source Sans 3",
  "Georgia",
  "Arial",
] as const;

const hex = z
  .string()
  .trim()
  .regex(/^#[0-9A-Fa-f]{6}$/, "Use six digits, for example #1B2A4A");

export const profileSchema = z.object({
  name: z.string().trim().min(2, "Enter the company name").max(200, "Use at most 200 characters"),
  legalName: z.string().trim().max(300, "Use at most 300 characters"),
  code: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9]{2,16}$/, "Use 2 to 16 letters or digits, for example VDTC"),
  address: z.string().trim().max(1000, "Use at most 1000 characters"),
  declarationText: z
    .string()
    .trim()
    .min(10, "Write the declaration candidates will tick")
    .max(1000, "Use at most 1000 characters"),
});
export type ProfileValues = z.infer<typeof profileSchema>;

export const brandingSchema = z.object({
  primary: hex,
  accent: hex,
  headingFont: z.enum(FONT_OPTIONS),
  bodyFont: z.enum(FONT_OPTIONS),
});
export type BrandingValues = z.infer<typeof brandingSchema>;

/** Light client check; the server is authoritative (exact domains, no wildcards). */
const DOMAIN = /^(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$/;

export function parseLines(text: string): string[] {
  return text
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function checkDomains(text: string): string | null {
  for (const d of parseLines(text)) {
    if (d.includes("*")) return `"${d}": wildcards are not allowed. List each domain exactly.`;
    if (!DOMAIN.test(d.toLowerCase())) return `"${d}" is not a valid domain such as vdtc.co.in.`;
  }
  return null;
}

export function checkOrigins(text: string): string | null {
  for (const o of parseLines(text)) {
    if (o.includes("*")) return `"${o}": wildcards are not allowed.`;
    try {
      const u = new URL(o);
      if (u.protocol !== "https:" && !(u.protocol === "http:" && u.hostname === "localhost")) {
        return `"${o}": only https origins are allowed (http only for localhost in development).`;
      }
      if (u.username || u.password) {
        return `"${o}": give only the origin, without a user name or password.`;
      }
      if (u.pathname !== "/" || u.search || u.hash) {
        return `"${o}": give only the origin, for example https://vdtc.co.in.`;
      }
    } catch {
      return `"${o}" is not a valid origin such as https://vdtc.co.in.`;
    }
  }
  return null;
}

const mailServer = {
  host: z
    .string()
    .trim()
    .min(1, "Enter the server name")
    .max(253)
    .regex(/^[A-Za-z0-9.-]+$/, "Enter a host name such as smtp.example.com"),
  security: z.enum(["starttls", "ssl"]),
  username: z.string().trim().max(254, "Use at most 254 characters"),
  password: z.string().max(512, "Use at most 512 characters"),
};

export const smtpSchema = z.object({
  smtpHost: mailServer.host,
  smtpPort: z.enum(["25", "465", "587"], { message: "Use port 25, 465 or 587" }),
  smtpSecurity: mailServer.security,
  smtpUsername: mailServer.username,
  smtpPassword: mailServer.password,
  imapHost: mailServer.host,
  imapPort: z.enum(["143", "993"], { message: "Use port 143 or 993" }),
  imapSecurity: mailServer.security,
  imapUsername: mailServer.username,
  imapPassword: mailServer.password,
  imapSentFolder: z
    .string()
    .trim()
    .min(1, "Enter the Sent folder name")
    .regex(/^[A-Za-z0-9 ._/[\]-]{1,100}$/, "Use letters, digits, spaces and . _ / [ ] - only"),
});
export type SmtpValues = z.infer<typeof smtpSchema>;

export const senderSchema = z.object({
  fromName: z.string().trim().min(1, "Enter the name shown as the sender").max(200),
  fromEmail: z
    .string()
    .trim()
    .min(1, "Enter the sender email")
    .email("Enter a valid email address"),
  loginUsername: z.string().trim().max(254),
  loginPassword: z.string().max(512),
});
export type SenderValues = z.infer<typeof senderSchema>;
