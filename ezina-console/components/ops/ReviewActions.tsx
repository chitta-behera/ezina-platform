"use client";

import { useState } from "react";
import { Modal } from "@/components/ops/Modal";
import { useToast } from "@/components/ops/Toast";
import { Button } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { opsBuyingApi } from "@/lib/buying";
import { opsApi, type ReviewAction } from "@/lib/ops";

export const CONFLICT = "This record was just updated by someone else. Reload to see the latest.";

interface Props {
  kind: "farmer" | "crop" | "buying_request";
  id: string;
  name: string;
  updatedAt: string | null;
  /** buying requests: the version the page shows (optimistic locking) */
  expectedVersion?: number;
  canReview: boolean;
  canApprove: boolean;
  approveBlockedReason?: string | null;
  fields: Record<string, string>;
  onDone: () => void; // reload the record and the queue counts
  onConflict: () => void; // reload to show the latest
}

/** Approve (confirm), Reject (reason required) and Request info (note + fields required), with toasts. */
export function ReviewActions({ kind, id, name, updatedAt, expectedVersion, canReview, canApprove, approveBlockedReason, fields, onDone, onConflict }: Props) {
  const toast = useToast();
  const [open, setOpen] = useState<ReviewAction | null>(null);
  const [note, setNote] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function start(a: ReviewAction) {
    setOpen(a);
    setNote("");
    setPicked([]);
    setError(null);
  }

  async function submit() {
    if (!open) return;
    if ((open === "reject" || open === "request_info") && !note.trim()) {
      const who = kind === "buying_request" ? "buyer" : "farmer";
      setError(open === "reject" ? `Please give the reason. It is sent to the ${who}.` : `Please say what is needed. It is sent to the ${who}.`);
      return;
    }
    if (open === "request_info" && hasFields && picked.length === 0) {
      setError("Choose at least one thing to update.");
      return;
    }
    setBusy(true);
    setError(null);
    const body = { action: open, note: note.trim() || null, fields: open === "request_info" ? picked : null, expected_updated_at: updatedAt };
    try {
      if (kind === "buying_request") await opsBuyingApi.review(id, { action: open, note: body.note, expected_version: expectedVersion ?? 0 });
      else if (kind === "farmer") await opsApi.reviewFarmer(id, body);
      else await opsApi.reviewCrop(id, body);
      const verb = open === "approve" ? "approved" : open === "reject" ? "rejected" : "asked for more information";
      toast.show("ok", `${name}: ${verb}. ${kind === "buying_request" ? "The buyer gets an email." : "The WhatsApp message is on its way."}`);
      setOpen(null);
      onDone();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.code === "conflict") {
        toast.show("bad", CONFLICT);
        setOpen(null);
        onConflict();
      } else if (e instanceof ApiError && e.status === 422) {
        setError(e.message);
      } else {
        toast.show("bad", e instanceof Error ? e.message : "Something went wrong.");
        setOpen(null);
        onConflict();
      }
    } finally {
      setBusy(false);
    }
  }

  const hasFields = Object.keys(fields).length > 0;
  if (!canReview) return <p className="text-sm text-muted">Only records pending review can be approved, rejected or sent back.</p>;

  const title = { approve: `Approve ${name}?`, reject: `Reject ${name}`, request_info: "Request information" };
  return (
    <div>
      <div className="flex flex-wrap gap-2">
        <span title={canApprove ? undefined : (approveBlockedReason ?? undefined)} className="inline-flex">
          <Button onClick={() => start("approve")} disabled={!canApprove} aria-describedby={canApprove ? undefined : `${id}-why`}>
            Approve
          </Button>
        </span>
        <Button variant="secondary" onClick={() => start("request_info")}>
          Request info
        </Button>
        <Button variant="danger" onClick={() => start("reject")}>
          Reject
        </Button>
      </div>
      {!canApprove && approveBlockedReason && (
        <p id={`${id}-why`} className="mt-2 text-xs text-warn">
          {approveBlockedReason}
        </p>
      )}
      {open && (
        <Modal title={title[open]} onClose={() => !busy && setOpen(null)}>
          <div className="space-y-4">
            {open === "approve" && (
              <p className="text-sm text-ink">
                {kind === "farmer"
                  ? "The farmer will be able to register crops. The farmer gets a WhatsApp message."
                  : kind === "crop"
                    ? "Buyers will be able to see this crop. The farmer gets a WhatsApp message."
                    : "The request becomes active and is used to find matching crops. The buyer gets an email."}
              </p>
            )}
            {open === "request_info" && hasFields && (
              <fieldset>
                <legend className="text-sm font-medium text-ink">What must the farmer update?</legend>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  {Object.entries(fields).map(([k, label]) => (
                    <label key={k} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={picked.includes(k)}
                        onChange={(e) => setPicked((p) => (e.target.checked ? [...p, k] : p.filter((x) => x !== k)))}
                        className="accent-[var(--color-orange-strong)]"
                      />
                      {label}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
            {open !== "approve" && (
              <div>
                <label htmlFor="review-note" className="block text-sm font-medium text-ink">
                  {open === "reject" ? `Reason (sent to the ${kind === "buying_request" ? "buyer" : "farmer"})` : `Note (sent to the ${kind === "buying_request" ? "buyer" : "farmer"})`}
                </label>
                <textarea
                  id="review-note"
                  rows={3}
                  maxLength={1000}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  className="mt-1 w-full rounded-[var(--radius-btn)] border border-line bg-paper px-3 py-2 text-sm"
                />
              </div>
            )}
            {error && (
              <p role="alert" className="text-sm text-bad">
                {error}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setOpen(null)} disabled={busy}>
                Cancel
              </Button>
              <Button variant={open === "reject" ? "danger" : "primary"} loading={busy} onClick={submit}>
                {open === "approve" ? "Approve" : open === "reject" ? "Reject" : "Send request"}
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
