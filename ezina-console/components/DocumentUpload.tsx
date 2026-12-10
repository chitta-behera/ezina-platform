"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui";
import { api, type BuyerDocument } from "@/lib/api";

const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";
const MAX_MB = 10;

export function DocumentPreview({ doc, tall = false }: { doc: BuyerDocument; tall?: boolean }) {
  if (doc.preview === "image") {
    return (
      <a href={doc.url} target="_blank" rel="noopener noreferrer" className="block">
        <img src={doc.url} alt={doc.name ?? doc.kind} className={`w-full rounded-md border border-line bg-cream object-contain ${tall ? "max-h-[520px]" : "max-h-48"}`} />
      </a>
    );
  }
  if (doc.preview === "pdf") {
    return <iframe src={doc.url} title={doc.name ?? doc.kind} className={`w-full rounded-md border border-line ${tall ? "h-[520px]" : "h-48"}`} />;
  }
  return (
    <a href={doc.url} className="text-sm font-medium text-orange-ink underline">
      Download
    </a>
  );
}

export function DocumentUpload({
  kind,
  label,
  current,
  disabled,
  error,
  onUploaded,
}: {
  kind: BuyerDocument["kind"];
  label: string;
  current?: BuyerDocument;
  disabled?: boolean;
  error?: string;
  onUploaded: (d: BuyerDocument) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  async function pick(file: File | undefined) {
    if (!file) return;
    setMsg(null);
    if (file.size > MAX_MB * 1024 * 1024) {
      setMsg(`The file is too large (at most ${MAX_MB} MB).`);
      return;
    }
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    setBusy(true);
    try {
      onUploaded(await api<BuyerDocument>("/buyer/documents", { form }));
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  const problem = msg ?? error;
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium text-ink">{label}</p>
      <div className={`rounded-[var(--radius-btn)] border border-dashed p-4 ${problem ? "border-bad" : "border-line"} bg-cream/50`}>
        {current ? (
          <div className="space-y-3">
            <DocumentPreview doc={current} />
            <p className="text-xs text-muted">
              {current.name ?? "Uploaded file"} · {(current.size / 1024).toFixed(0)} KB
            </p>
          </div>
        ) : (
          <p className="text-sm text-muted">A photo (JPEG, PNG, WebP) or a PDF, up to {MAX_MB} MB.</p>
        )}
        <input ref={input} type="file" accept={ACCEPT} className="hidden" onChange={(e) => void pick(e.target.files?.[0])} />
        <Button type="button" variant="secondary" className="mt-3" loading={busy} disabled={disabled} onClick={() => input.current?.click()}>
          {current ? "Replace file" : "Upload file"}
        </Button>
      </div>
      {problem && <p className="text-xs text-bad">{problem}</p>}
    </div>
  );
}
