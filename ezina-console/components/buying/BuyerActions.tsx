"use client";

import Link from "next/link";
import { useState } from "react";
import { CONFLICT } from "@/components/buying/RequestForm";
import { Modal } from "@/components/ops/Modal";
import { useToast } from "@/components/ops/Toast";
import { Button, TextArea } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { buyingApi, type BuyingRequest, type BuyingRequestDetail } from "@/lib/buying";

const link = "inline-flex items-center justify-center rounded-[var(--radius-btn)] px-4 py-2.5 text-sm font-semibold";

/** The buttons the server allows for this request now (`actions`), with a confirmation for Cancel. */
export function BuyerActions({ r, onChanged, compact = false }: { r: BuyingRequest; onChanged: (r?: BuyingRequestDetail) => void; compact?: boolean }) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const has = (a: string) => r.actions.includes(a as never);

  async function run(name: string, call: () => Promise<BuyingRequestDetail>, done: string) {
    setBusy(name);
    try {
      const out = await call();
      toast.show("ok", done);
      setCancelling(false);
      onChanged(out);
    } catch (e) {
      toast.show("bad", e instanceof ApiError && e.code === "conflict" ? CONFLICT : e instanceof Error ? e.message : "Something went wrong.");
      setCancelling(false);
      onChanged();
    } finally {
      setBusy(null);
    }
  }

  const size = compact ? "px-3 py-1.5 text-xs" : "";
  return (
    <div className="flex flex-wrap gap-2">
      {has("submit") && (
        <Button className={size} loading={busy === "submit"} onClick={() => run("submit", () => buyingApi.submit(r.id, r.version), "Sent to Ezina for review.")}>
          Submit
        </Button>
      )}
      {has("edit") && (
        <Link href={`/buyer/requests/${r.id}/edit`} className={`${link} ${size} border border-line bg-paper text-ink hover:bg-cream`}>
          Edit
        </Link>
      )}
      {has("renew") && (
        <Link href={`/buyer/requests/new?renew=${r.id}`} className={`${link} ${size} ${r.expiring_soon || r.status === "expired" ? "bg-orange-strong text-white hover:bg-orange-stronger" : "border border-line bg-paper text-ink hover:bg-cream"}`}>
          Renew
        </Link>
      )}
      {has("pause") && (
        <Button variant="secondary" className={size} loading={busy === "pause"} onClick={() => run("pause", () => buyingApi.pause(r.id, r.version), "Paused. It isn't used for matching until you resume it.")}>
          Pause
        </Button>
      )}
      {has("resume") && (
        <Button variant="secondary" className={size} loading={busy === "resume"} onClick={() => run("resume", () => buyingApi.resume(r.id, r.version), "Resumed.")}>
          Resume
        </Button>
      )}
      {has("cancel") && (
        <Button variant="ghost" className={size} onClick={() => setCancelling(true)}>
          Cancel request
        </Button>
      )}
      {cancelling && (
        <Modal title={`Cancel the ${r.crop_name} request?`} onClose={() => busy === null && setCancelling(false)}>
          <div className="space-y-4">
            <p className="text-sm text-ink">It stops being used for matching. This can&apos;t be undone (you can create a new request later).</p>
            <TextArea label="Reason" optional rows={2} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setCancelling(false)} disabled={busy !== null}>
                Keep it
              </Button>
              <Button variant="danger" loading={busy === "cancel"} onClick={() => run("cancel", () => buyingApi.cancel(r.id, r.version, reason.trim() || null), "Request cancelled.")}>
                Cancel request
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
