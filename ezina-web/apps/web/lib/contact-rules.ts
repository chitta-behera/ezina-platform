/**
 * Contact form validation rules, shared by the browser form (components/ContactForm.tsx) and the Cloudflare Pages
 * Function that sends the email (functions/api/contact.ts), so both always check the same thing.
 *
 * Plain TypeScript with relative imports only: the Pages Function is bundled by Wrangler, which does not know the
 * "@/..." path alias.
 */
import { contactPage } from "../content/site";

export const CONTACT_FIELDS = ["firstName", "lastName", "phone", "email", "company", "message"] as const;
export type ContactFieldName = (typeof CONTACT_FIELDS)[number];

export const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
export const PHONE_RE = /^[+()\d\s.-]{7,24}$/;

/** Upper limits for the single-line fields (the form has no visible limit; the server enforces these). */
export const MAX_LEN: Record<Exclude<ContactFieldName, "message">, number> = {
  firstName: 100,
  lastName: 100,
  phone: 24,
  email: 254,
  company: 200,
};

const tooLong = "This is too long.";

/** Returns the error message for one field, or undefined when the value is valid. `raw` is trimmed here. */
export function validateContactField(name: ContactFieldName, raw: string, c = contactPage): string | undefined {
  const v = raw.trim();
  switch (name) {
    case "phone":
      if (!v) return undefined; // optional
      return PHONE_RE.test(v) && (v.match(/\d/g)?.length ?? 0) >= 7 ? undefined : c.errors.phone;
    case "email":
      if (!v) return c.errors.required;
      if (v.length > MAX_LEN.email) return c.errors.email;
      return EMAIL_RE.test(v) ? undefined : c.errors.email;
    case "message":
      if (!v) return c.errors.required;
      if (v.length < c.messageMin) return c.errors.messageMin;
      if (v.length > c.messageMax) return c.errors.messageMax;
      return undefined;
    default:
      if (!v) return c.errors.required;
      return v.length > MAX_LEN[name] ? tooLong : undefined;
  }
}
