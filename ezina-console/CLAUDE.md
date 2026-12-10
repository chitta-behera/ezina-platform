# ezina-console

Next.js 16 (App Router, `--webpack`) + React 19 + TypeScript (strict) + Tailwind v4. pnpm, standalone project (not part
of the ezina-web workspace). See `README.md`.

- All data via `lib/api.ts` → `/api/*`, proxied to ezina-core by `next.config.ts` rewrites. No secrets, no direct
  database access, no other backend. Every permission is enforced by ezina-core; the UI only hides what a role
  can't do.
- Brand tokens live in `app/globals.css` (copied from `ezina-web/packages/ui/src/theme.css`); use them, not new colours.
  Buttons with white text use `orange-strong`; orange text uses `orange-ink` (contrast).
- Pages that read the query string (`useSearchParams`) are wrapped in `<Suspense>`. `useMe(ROLES)` takes a
  module-level constant.
- The Ops review pages (`app/ops/*`, `components/ops/*`) call ezina-core only through `lib/ops.ts` (`opsApi`); never
  ezina-connect. Review dialogs send `expected_updated_at`; a 409 `conflict` shows the reload message.
- Buying requests call ezina-core through `lib/buying.ts` only. Buyer buttons come from the request's `actions`
  (the server decides); every change sends `expected_version`; a 409 `conflict` shows the reload message.
- Matches and prices call ezina-core through `lib/matching.ts` and `lib/prices.ts` only. Match actions send
  `expected_version`; buyer views never show a farmer's identity before `connected` (the server already hides it).
  Charts follow the dataviz rules (validated palette, direct labels, a table view).
- Component tests: Vitest + React Testing Library in `__tests__/` (`pnpm test`); mock `fetch` with
  `__tests__/mockApi.ts`.
- Before finishing: `pnpm lint && pnpm typecheck && pnpm test && pnpm build` must pass. After a task, update `../docs/progress.md`.
