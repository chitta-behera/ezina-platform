/**
 * POST /api/contact: the "Talk to us" form (apps/web/components/ContactForm.tsx) sends its JSON here, and this
 * Cloudflare Pages Function emails it to the Ezina team through Zoho SMTP (worker-mailer, port 465 or 587).
 *
 * Contract (see ezina-web/README.md "Contact form API contract"):
 *   200 { ok: true }
 *   400 { ok: false, errors: { "<field>": "<message>" } }
 *   403 / 405 / 413 / 415 { ok: false }   bad origin, method, size or content type
 *   500 { ok: false }                     missing configuration
 *   502 { ok: false }                     SMTP failure
 *
 * Settings are Cloudflare Pages secrets (pushed from ezina-web/.env by `pnpm cf:secrets` / `pnpm cf:deploy`;
 * locally they come from ezina-web/.dev.vars). Never log message bodies or the visitor's details.
 */
import { WorkerMailer } from "worker-mailer";
import { CONTACT_FIELDS, validateContactField, type ContactFieldName } from "../../apps/web/lib/contact-rules";

export interface Env {
  ZOHO_SMTP_HOST?: string;
  ZOHO_SMTP_PORT?: string;
  ZOHO_SMTP_USER?: string;
  ZOHO_SMTP_APP_PASSWORD?: string;
  /** Sender address (a Zoho mailbox or alias of ZOHO_SMTP_USER), e.g. noreply@ezina.ai. */
  CONTACT_FROM_EMAIL?: string;
  /** Where enquiries arrive; comma-separate several addresses. */
  CONTACT_TO_EMAIL?: string;
}

const MAX_BODY_BYTES = 16_384;
const SMTP_TIMEOUT_MS = 10_000; // the browser gives up after 15 s

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });

/** Single-line value: no line breaks (prevents email header injection), trimmed. */
const oneLine = (v: unknown) => (typeof v === "string" ? v.replace(/[\r\n\t]+/g, " ").trim() : "");
/** Display names: also drop characters that have a meaning in address headers. */
const displayName = (v: string) => v.replace(/["<>\\,;:@]/g, "").trim();

export const onRequest: PagesFunction<Env> = async ({ request, env }) => {
  if (request.method !== "POST")
    return new Response(JSON.stringify({ ok: false }), {
      status: 405,
      headers: { "Content-Type": "application/json; charset=utf-8", Allow: "POST" },
    });

  // Only the site itself may post here (browsers always send Origin on a cross-site or fetch POST).
  const origin = request.headers.get("Origin");
  if (origin !== new URL(request.url).origin) return json(403, { ok: false });

  if (!(request.headers.get("Content-Type") ?? "").toLowerCase().startsWith("application/json"))
    return json(415, { ok: false });
  if (Number(request.headers.get("Content-Length") ?? 0) > MAX_BODY_BYTES) return json(413, { ok: false });

  let raw: string;
  try {
    raw = await request.text();
  } catch {
    return json(400, { ok: false });
  }
  if (raw.length > MAX_BODY_BYTES) return json(413, { ok: false });

  let body: Record<string, unknown>;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return json(400, { ok: false });
    body = parsed as Record<string, unknown>;
  } catch {
    return json(400, { ok: false });
  }

  // Honeypot (the form never sends it filled): pretend success, send nothing.
  if (oneLine(body.website)) return json(200, { ok: true });

  const values = {} as Record<ContactFieldName, string>;
  const errors: Partial<Record<ContactFieldName, string>> = {};
  for (const name of CONTACT_FIELDS) {
    const v = body[name];
    values[name] =
      name === "message"
        ? (typeof v === "string" ? v : "").replace(/\r\n?/g, "\n").trim()
        : oneLine(v);
    const err = validateContactField(name, values[name]);
    if (err) errors[name] = err;
  }
  if (Object.keys(errors).length) return json(400, { ok: false, errors });

  const missing = (
    ["ZOHO_SMTP_HOST", "ZOHO_SMTP_USER", "ZOHO_SMTP_APP_PASSWORD", "CONTACT_FROM_EMAIL", "CONTACT_TO_EMAIL"] as const
  ).filter((k) => !env[k]?.trim());
  if (missing.length) {
    console.error("[contact] missing configuration", { missing });
    return json(500, { ok: false });
  }

  const port = Number(env.ZOHO_SMTP_PORT || 465);
  const to = env.CONTACT_TO_EMAIL!.split(",").map((a) => a.trim()).filter(Boolean);
  const fullName = `${values.firstName} ${values.lastName}`;

  // The page URL comes from the browser: show it only if it is a page of this site.
  const pageUrl = oneLine(body.pageUrl);
  const siteOrigin = new URL(request.url).origin;
  const safePageUrl = pageUrl.startsWith(`${siteOrigin}/`) && pageUrl.length <= 500 ? pageUrl : "";

  const lines = [
    "New enquiry from the Ezina website",
    "",
    `Name:     ${fullName}`,
    `Email:    ${values.email}`,
    ...(values.phone ? [`Phone:    ${values.phone}`] : []),
    `Company:  ${values.company}`,
    "",
    "Message:",
    values.message,
    "",
    "---",
    `Received: ${new Date().toISOString().slice(0, 16).replace("T", " ")} UTC`,
    ...(safePageUrl ? [`Page:     ${safePageUrl}`] : []),
    "Reply to this email to answer the visitor directly.",
  ];

  try {
    await WorkerMailer.send(
      {
        host: env.ZOHO_SMTP_HOST!.trim(),
        port,
        secure: port === 465, // implicit TLS on 465; STARTTLS on 587
        startTls: port !== 465,
        credentials: { username: env.ZOHO_SMTP_USER!.trim(), password: env.ZOHO_SMTP_APP_PASSWORD!.trim() },
        authType: ["plain", "login"],
        socketTimeoutMs: SMTP_TIMEOUT_MS,
        responseTimeoutMs: SMTP_TIMEOUT_MS,
      },
      {
        from: { name: `${displayName(fullName) || "Visitor"} via Ezina Website`, email: env.CONTACT_FROM_EMAIL!.trim() },
        to,
        reply: { name: displayName(fullName), email: values.email },
        subject: `[Ezina website] New enquiry: ${fullName}, ${values.company}`,
        text: lines.join("\n"),
      },
    );
  } catch (e) {
    // No visitor data in the log; the SMTP error text names only the server's response.
    console.error("[contact] SMTP send failed", { error: e instanceof Error ? e.message : String(e) });
    return json(502, { ok: false });
  }

  return json(200, { ok: true });
};
