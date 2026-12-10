import type { ReactNode } from "react";

export function Section({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="rounded-[var(--radius-card)] border border-line bg-paper p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-display text-lg font-bold text-navy">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Fields({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs text-muted uppercase">{k}</dt>
          <dd className="mt-0.5 break-words text-ink">{v === null || v === undefined || v === "" ? "—" : v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** OpenStreetMap embed with a marker (no API key, no script). */
export function MapEmbed({ lat, lng, label }: { lat: number; lng: number; label: string }) {
  const d = 0.01;
  const src = `https://www.openstreetmap.org/export/embed.html?bbox=${lng - d}%2C${lat - d}%2C${lng + d}%2C${lat + d}&layer=mapnik&marker=${lat}%2C${lng}`;
  return (
    <div>
      <iframe title={label} src={src} className="h-64 w-full rounded-md border border-line" loading="lazy" referrerPolicy="no-referrer" />
      <a href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=15/${lat}/${lng}`} target="_blank" rel="noreferrer" className="mt-1 inline-block text-xs text-orange-ink underline">
        {lat.toFixed(5)}, {lng.toFixed(5)}: open the map
      </a>
    </div>
  );
}
