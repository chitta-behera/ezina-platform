# ezina-console – admin, operations and buyer frontend

Next.js (App Router) + TypeScript + Tailwind v4, with the Ezina brand and logo. All data comes from ezina-core
(`../ezina-core`): the console proxies `/api/*` to it (`CORE_API_URL`, default `http://localhost:8001`), so the
browser only talks to the console's own origin and the session cookie stays first-party.

```bash
pnpm install
pnpm dev          # http://localhost:3001  (ezina-core must run on :8001)
pnpm lint && pnpm typecheck && pnpm test && pnpm build   # test: Vitest + React Testing Library (jsdom)
pnpm start        # production server on :3001 after build
```

`CORE_API_URL` is read when the server starts / builds (set it in the environment for production).

## Pages

| Path | Who | What |
|---|---|---|
| `/signup` | everyone | Create account: first/last name, email, password + confirm, terms checkbox; Continue with Google |
| `/check-email`, `/verify-email` | new buyers | "Check your email", then the link from the email |
| `/signin`, `/forgot-password`, `/reset-password` | everyone | Sign in (email + password, or Google), password reset |
| `/set-password` | new operation users | Link from the invite email |
| `/onboarding/profile`, `/onboarding/business` | buyers | The two screens after the first sign-in |
| `/buyer` | buyers | Verification status, notes from Ezina; once verified, the buying requests: tabs (Open, Active, Pending review, Needs changes, Paused, Drafts, Closed, All), key facts, the Ops note, "Expires in X days" and Renew, actions allowed by the server, and "N new farmer matches" linking to the request's matched farmers (`#matches`) |
| `/buyer/requests/new` | verified buyers | The request form (conditional fields, browser checks matching the server's, Save draft), then a summary before Submit; `?renew=<id>` prefills from a request, dates blank |
| `/buyer/requests/[id]`, `/buyer/requests/[id]/edit` | buyers | Detail with history and actions (Cancel asks to confirm, optional reason); matched farmers (no identity until connected; Interested / Not interested; the "show my company name to farmers" setting); edit (an active / paused request goes back to review, with a warning). The form suggests places (counties, sub-counties, districts, towns) and shows recent published prices for the crop |
| `/staff/buyers`, `/staff/buyers/[id]` | admin, operation | Buyer list by status, details, documents, review actions, history |
| `/staff/users` | admin | Create operation users (invite email), deactivate / reactivate, resend invites |
| `/ops/farmers` | admin, operation | Farmer queue: tabs Pending review / Needs info / Approved / Rejected / All with counts; name, masked phone, type, address, submitted date, name and face check badges (mismatch / partial highlighted); type, check and "only flagged" filters, search, paging |
| `/ops/farmers/[id]` | admin, operation | All details and the organisation; verification panel (entered vs extracted name, ID photo and selfie side by side with the check results); documents (image: click to enlarge, PDF: viewer, other: download); crops; history with the WhatsApp message state; Approve (confirm), Reject (reason), Request info (note + fields); hand a farmer back to the bot |
| `/ops/crops` | admin, operation | Crop queue: crop, variety, version, farmer and farmer status, area, harvest month, expected / sale quantity, submitted; flags crops that can't be approved yet |
| `/ops/buying-requests` | admin, operation | Buying request queue: tabs Pending review / Needs info / Active / Paused / Rejected / Expired / All with counts; crop, country, frequency, location and delivery-date filters, search |
| `/ops/buying-requests/[id]` | admin, operation | All fields with the per-kg values, locations, buyer and company with verification status, changes since the last approval, history; Approve / Reject / Request info (note only), sent with the version (409 → reload message) |
| `/ops/matches` | admin, operation | Match queue: tabs Suggested / Approved / Waiting for answers / Both interested / Connected / Closed / All with counts; crop, country, district, flag, score range and date filters, search, sort (best score first); select and approve in bulk |
| `/ops/matches/[id]` | admin, operation | Crop and request side by side (map, photos, sourcing areas), score breakdown, price check against the median, answers and WhatsApp state, history; Approve and notify / Reject (reason) / Note / Connect, sent with the version (409 → reload message) |
| `/ops/matches/request/[id]` | admin, operation | All matches of one buying request and how much they can supply together against the buyer's range |
| `/ops/prices` | admin, operation | Median price per kg over time (combined, offers, market; the p25–p75 band), table view, the source of the latest figure; market CSV import and delete |
| `/ops/settings/matching` | admin (edit), operation (read) | Weights, threshold, tolerances, auto-approve, farmer daily limit, price rules with a change log; background job runs and "Run now" (admin) |
| `/ops/crops/[id]` | admin, operation | All details, photos, the field on a map (OpenStreetMap embed), the changes since the last approval (version > 1), history; Approve is disabled, with the reason, until the farmer is approved |

`/` sends each user to the right place (`next` from `GET /api/me`; staff land on `/ops/farmers`).

### Ops review

The pages use one typed client, `lib/ops.ts` (`opsApi`), for ezina-core's `/api/admin/*`; the console never calls
ezina-connect. Only admin and operation users can open them, and ezina-core checks the role on every call. After a
decision the page shows a toast, reloads the record and the counts; if someone else changed the record first,
ezina-core answers 409 and the page shows "This record was just updated by someone else. Reload to see the latest."
and reloads. The farmer's WhatsApp message is sent by ezina-connect from ezina-core's outbox; its state appears in
the history.

Buying requests use `lib/buying.ts` (`buyingApi`, `opsBuyingApi`, `referenceApi`) and `components/buying/*`; matches
`lib/matching.ts` (`opsMatchApi`, `buyerMatchApi`), prices `lib/prices.ts` (`priceApi`).

Component tests are in `__tests__/` (buying request form, actions and review; queue, detail pages, verification panel, file previews, review dialogs incl.
required text and the conflict message). There is no browser end-to-end setup; the end-to-end happy path is an API
test in ezina-core (`tests/test_ops_review.py`).

The brand tokens in `app/globals.css` and the logo in `public/` are copied from `ezina-web` (the console is
self-contained, like ezina-web).
