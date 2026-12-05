# Ezina web

The marketing site for **www.ezina.ai** ("AI-Powered Agri Trade"), in a small pnpm workspace that will also hold
the future buyer/partner dashboard (`app.ezina.ai`).

```
ezina-web/
├─ apps/
│  └─ web/              # Marketing site: Next.js (App Router) + Tailwind, static export
│     ├─ content/site.ts   ← ALL copy, stats, FAQs, links and flags
│     ├─ app/              # routes: /, /privacy, /terms, sitemap.xml, robots.txt, icons
│     ├─ components/       # page sections and building blocks
│     └─ public/           # images, og-image.png, logo.png, Cloudflare _headers
├─ functions/api/contact.ts  # Cloudflare Pages Function: POST /api/contact emails the contact form (Zoho SMTP)
├─ scripts/cloudflare.mjs    # build / local preview / secrets / deploy with Wrangler
├─ wrangler.toml             # Pages project name, output dir, nodejs_compat
├─ packages/
│  ├─ ui/               # @ezina/ui: brand tokens (theme.css), Logo, ButtonLink
│  └─ config/           # @ezina/config: shared Tailwind base, tsconfig, ESLint
└─ (future) apps/app    # buyer/partner dashboard at app.ezina.ai, reusing @ezina/ui; not built yet
```

This folder is self-contained: its own `package.json`, `pnpm-lock.yaml`, build and deployment. It does not depend
on the Python backend (`ezina-connect/`) or anything else in this repository. The contact-form email settings are
in `ezina-web/.env` (see "Contact form email").

## Requirements

- Node.js 20.9+ (22 recommended; see `.node-version`)
- pnpm 10 (`corepack enable pnpm`, or `npm i -g pnpm@10`)

## Commands (run in `ezina-web/`)

```bash
pnpm install       # install everything
pnpm dev           # http://localhost:3000 # npx pnpm@10.34.9 dev
pnpm build         # static export to apps/web/out
pnpm start         # serve apps/web/out locally to check the export
pnpm lint          # ESLint across the workspace
pnpm typecheck     # TypeScript across the workspace (and functions/)
pnpm cf:deploy     # build + upload secrets + deploy to Cloudflare Pages (production)
pnpm cf:dev        # build + serve site and functions locally on http://localhost:8788
pnpm cf:secrets    # upload only the contact-form secrets
```

`dev` and `build` use webpack (`--webpack`). On Windows with pnpm, Turbopack (the Next 16 default) currently
fails to load Tailwind's native CSS engine (`lightningcss`); webpack builds the same output reliably.

## Editing content

Everything a visitor reads is in **`apps/web/content/site.ts`**: hero, stats, chat examples, audience cards,
steps, verification examples, validation story, pricing model, FAQ, founders, footer, legal pages, SEO text and links.
Components only render that file. You don't need to touch components to change copy.

- **Placeholders**: anything containing `[TODO` still needs real content. Search the file for `[TODO`.
- **Stats strip**: each stat has `confirmed`. Only `confirmed: true` stats are shown. Set the real value, then
  flip it to `true`.
- **Founder LinkedIn**: replace `"[TODO: LinkedIn URL]"` with the URL; the card switches to a link automatically.
- **FAQ**: edit `faq.items`. The FAQPage JSON-LD is generated from the same data (placeholders are left out).
- **Images**: founder photos live in `public/images/` as `.webp` + `.jpg` (256×256). Keep the same names, or
  change the `photo` path in `site.ts`.

Honesty rules (from the original site): always say what is verified and what is uncertain; verification never
guarantees a sale, price or payment; don't add customers, numbers, quotes or results that aren't real; Ezina is
not a marketplace (no "shop", "cart", "buy now" or "listings for sale").

## "Get Started" and "Log in"

In `content/site.ts`:

```ts
export const getStartedUrl: string | null = null; // e.g. `${links.appUrl}${links.signupPath}` when the app is live
export const loginUrl: string | null = null;      // e.g. `${links.appUrl}${links.loginPath}`
```

- `getStartedUrl` is not used by any button right now. The hero and closing buttons are "Explore Ezina"
  (`exploreEzina` in `site.ts`), which scroll to "How Ezina works". When the app launches, set `getStartedUrl` and
  render `components/GetStarted.tsx` (or point `exploreEzina.href` at the app) where a Get Started is wanted.
- `loginUrl: null`: "Log in" is hidden in the header and mobile menu.

Rebuild and redeploy after changing them.

## Unused: Validation story

The "Validation story" section (`components/home/ValidationStory.tsx` + `StoryShowcase.tsx`) was removed from the
home page on 2026-11-30 because it used an illustrative scenario, not a real case. The code is kept but not used.
Re-enable it when there is a real case study: add the content in the `ValidationStoryContent` shape (defined in
`StoryShowcase.tsx`) to `content/site.ts`, then render `<ValidationStory content={...} />` in `app/page.tsx`.

## Stats strip

`stats` in `content/site.ts`, one line per stat: `display` is the final text (always in the static HTML) and
`countTo` is the number the count-up animates to (`null` = static text, like "24/7").

## Contact form API contract (`/contact`, "Talk to us")

The browser side is `apps/web/lib/contact.ts` (`submitContact(data)`); the server side is the Cloudflare Pages
Function `functions/api/contact.ts` (see "Contact form email" below). Field rules are shared by both in
`apps/web/lib/contact-rules.ts`. The browser side is set by two build-time environment variables (see
`apps/web/.env.example`):

| Variable | Values | Effect |
|---|---|---|
| `NEXT_PUBLIC_CONTACT_MODE` | `mock` (default) / `api` | `mock`: no request; waits ~1 s, logs the payload to the browser console, shows success |
| `NEXT_PUBLIC_CONTACT_API_URL` | URL or same-origin path | Endpoint for `api` mode |

`pnpm cf:build`, `cf:dev` and `cf:deploy` build with `NEXT_PUBLIC_CONTACT_MODE=api` and
`NEXT_PUBLIC_CONTACT_API_URL=/api/contact` (same origin, so no CORS). Plain `pnpm dev` / `pnpm build` stay in mock mode
unless `apps/web/.env.local` says otherwise.

**Request:** `POST <NEXT_PUBLIC_CONTACT_API_URL>`, `Content-Type: application/json`, 15 s client timeout.

```json
{
  "firstName": "string (required)",
  "lastName": "string (required)",
  "email": "string (required, valid email)",
  "phone": "string (optional; omitted when empty)",
  "company": "string (required)",
  "message": "string (required, 20 to 2000 characters)",
  "pageUrl": "string (page the form was sent from)",
  "submittedAt": "string (ISO-8601, browser time)"
}
```

Values are trimmed. `phone` was added to the original draft contract because the form collects it.

**Responses:**

| Status | Body | Form shows |
|---|---|---|
| `200` | `{ "ok": true }` | Success panel ("Thank you! We'll be in touch shortly.") |
| `400` | `{ "ok": false, "errors": { "<field>": "<message>" } }` | Each message under its field (keys = the field names above); the first is focused |
| other, network error, timeout | — | "Something went wrong. Please try again or email hello@ezina.ai." (input kept) |

Spam: there is no CAPTCHA. A hidden honeypot field (`website`) is filled only by bots; when it is filled, the form
shows success and sends nothing (the function does the same if it ever receives `website`). The function validates
every field again, only accepts POSTs from its own origin with `Content-Type: application/json` (up to 16 KB), and
ignores `submittedAt` and any `pageUrl` that is not a page of the site. It has no rate limit of its own: add a
Cloudflare **Rate limiting rule** (Security → WAF) for `/api/contact`, for example 5 requests per minute per IP.

## Contact form email (Cloudflare Pages Function)

`functions/api/contact.ts` runs on Cloudflare at `POST https://www.ezina.ai/api/contact`. It sends one plain-text
email per enquiry through Zoho SMTP with [`worker-mailer`](https://www.npmjs.com/package/worker-mailer):
From "<Name> via Ezina Website" `<CONTACT_FROM_EMAIL>`, To `CONTACT_TO_EMAIL`, Reply-To the visitor, subject
"[Ezina website] New enquiry: <Name>, <Company>". Responses: 200, 400 with field errors, 403 (other origin),
405, 413, 415, 500 (settings missing), 502 (SMTP failed). Errors are logged without the visitor's details
(Cloudflare dashboard → the Pages project → Functions → real-time logs).

Settings are Cloudflare Pages **secrets**, read from **`ezina-web/.env`** (git-ignored; copy `ezina-web/.env.example`
to start; another file with `EZINA_ENV_FILE=path`). Only these keys are used:

| Key | Example |
|---|---|
| `ZOHO_SMTP_HOST` | `smtp.zoho.in` |
| `ZOHO_SMTP_PORT` | `465` (implicit TLS; `587` uses STARTTLS; port 25 is blocked on Cloudflare) |
| `ZOHO_SMTP_USER` | the Zoho mailbox you log in with |
| `ZOHO_SMTP_APP_PASSWORD` | a Zoho **app password** for that mailbox |
| `CONTACT_FROM_EMAIL` | `noreply@ezina.ai` (must be that mailbox or one of its aliases) |
| `CONTACT_TO_EMAIL` | where enquiries arrive; comma-separate several |

`pnpm cf:secrets` (also run by `cf:deploy`) uploads them to the production environment. After changing a value in
`ezina-web/.env`, run `pnpm cf:deploy` again: a Pages deployment picks up secrets when it is created.

**Local test:** `pnpm cf:dev` writes `ezina-web/.dev.vars` (git-ignored) from the same keys and serves the site and
function at http://localhost:8788; a submitted form sends a real email. It needs Cloudflare's local runtime
(`workerd.exe`); on a Windows PC where Smart App Control / an application control policy blocks it, test on the
deployed site instead.

## Deploying to Cloudflare Pages (Wrangler, from this PC)

The site is uploaded from your machine with Wrangler, not by dragging `apps/web/out` into the dashboard: a
dashboard upload ignores `functions/`, so `/api/contact` would not exist.

1. Once: `npx wrangler login` (opens the browser).
2. Every release, from `ezina-web/`: **`pnpm cf:deploy`**. It
   - builds the site with the contact form in api mode,
   - creates the Pages project `ezina-web` (name in `wrangler.toml`, production branch `main`) if it does not exist,
   - uploads the contact-form secrets from `ezina-web/.env`,
   - deploys `apps/web/out` + `functions/` to production (`--branch main`), whatever git branch you are on.
3. Once, in the dashboard (the Pages project):
   - **Custom domains**: add `www.ezina.ai`. Redirect the apex `ezina.ai` to `https://www.ezina.ai` (Bulk Redirect
     or a redirect rule), since every canonical URL uses `www`.
   - **Security → WAF → Rate limiting rule** for `/api/contact` (see the contract above).

`wrangler.toml` is the source of truth for the project's build output directory and compatibility settings
(`nodejs_compat`, needed by worker-mailer). If you later switch to Git-connected builds instead, keep the root
directory `ezina-web`, build command `pnpm install --frozen-lockfile && pnpm cf:build`, output `apps/web/out`, and set
the secrets with `pnpm cf:secrets`.

Cloudflare Pages serves `privacy.html` at `/privacy`, so the privacy policy is at
**https://www.ezina.ai/privacy**, which is the URL to give Meta for WhatsApp Business verification.
`public/_headers` sets long cache lifetimes for hashed assets and basic security headers.

## SEO and sharing

- Title, description, canonical, Open Graph and Twitter tags: `seo` in `site.ts` and `lib/metadata.ts`.
- The official logo is www.ezina.ai/logo.png (a 1254×1254 JPEG). `public/logo.png` is that file as a real PNG,
  untouched. `public/images/logo.webp` (header/footer), `images/logo-avatar.webp` (chat profile picture),
  `app/icon.png`, `app/apple-icon.png` and `og-image.png` (1200×630, about 38 KB) were generated from it with only the
  empty margin trimmed. Replace the files to change them.
- `sitemap.xml` and `robots.txt` are generated from `app/sitemap.ts` and `app/robots.ts`.
- JSON-LD: Organization (in the layout) and FAQPage (in the FAQ section).
- Every URL uses `https://www.ezina.ai` (`siteUrl` in `site.ts`).

## Adding the dashboard later (`apps/app`)

Create `apps/app` as its own Next.js app, add `"@ezina/ui": "workspace:*"` and `"@ezina/config": "workspace:*"`,
import `@ezina/config/tailwind/base.css` and `@ezina/ui/theme.css` in its global CSS, and add `@ezina/ui` to
`transpilePackages`. It deploys as a separate Cloudflare project (or other host) at `app.ezina.ai`.
