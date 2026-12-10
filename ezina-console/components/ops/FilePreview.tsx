"use client";

import { useState } from "react";
import { Modal } from "@/components/ops/Modal";
import type { FileLink } from "@/lib/ops";

/** Images inline (click to enlarge), PDFs in an embedded viewer, anything else as a download link. */
export function FilePreview({ file, label, height = "h-56" }: { file: FileLink; label: string; height?: string }) {
  const [open, setOpen] = useState(false);
  if (file.preview === "image") {
    return (
      <>
        <button type="button" onClick={() => setOpen(true)} className="block w-full cursor-zoom-in" aria-label={`Enlarge ${label}`}>
          <img src={file.url} alt={label} className={`${height} w-full rounded-md border border-line bg-cream object-contain`} />
        </button>
        {open && (
          <Modal title={label} onClose={() => setOpen(false)} wide>
            <img src={file.url} alt={label} className="max-h-[75vh] w-full object-contain" />
          </Modal>
        )}
      </>
    );
  }
  if (file.preview === "pdf") {
    return <iframe src={file.url} title={label} className={`${height} w-full rounded-md border border-line`} />;
  }
  return (
    <a href={file.url} className="text-sm font-medium text-orange-ink underline" download>
      Download {label}
    </a>
  );
}
