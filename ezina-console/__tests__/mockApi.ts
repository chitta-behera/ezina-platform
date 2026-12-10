import { vi } from "vitest";

type Handler = (url: URL, init: RequestInit) => { status?: number; body: unknown } | undefined;

/** Replaces fetch: each call goes to `handler`; returns the list of calls (path + query, method, JSON body). */
export function mockApi(handler: Handler) {
  const calls: { path: string; query: URLSearchParams; method: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init = {}) => {
    const url = new URL(String(input), "http://console.test");
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ path: url.pathname, query: url.searchParams, method: init.method ?? "GET", body });
    const r = handler(url, init) ?? { status: 404, body: { detail: "not found" } };
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "Content-Type": "application/json" } });
  });
  return calls;
}
