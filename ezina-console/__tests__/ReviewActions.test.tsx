import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CONFLICT, ReviewActions } from "@/components/ops/ReviewActions";
import { ToastProvider } from "@/components/ops/Toast";
import { mockApi } from "./mockApi";

const ok = { status: "approved", notification: "queued", review_action_id: "a1", updated_at: "2026-12-09T00:00:00Z" };

function setup(props: Partial<React.ComponentProps<typeof ReviewActions>> = {}) {
  const onDone = vi.fn();
  const onConflict = vi.fn();
  render(
    <ToastProvider>
      <ReviewActions kind="farmer" id="f1" name="John Kamau" updatedAt="2026-12-01T10:00:00Z" canReview canApprove fields={{ name: "Name", selfie: "Selfie" }} onDone={onDone} onConflict={onConflict} {...props} />
    </ToastProvider>,
  );
  return { onDone, onConflict, user: userEvent.setup() };
}

describe("ReviewActions", () => {
  it("asks for confirmation before approving, then posts the decision with the version seen", async () => {
    const calls = mockApi(() => ({ body: ok }));
    const { user, onDone } = setup();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(screen.getByRole("dialog", { name: "Approve John Kamau?" })).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    await user.click(screen.getAllByRole("button", { name: "Approve" }).at(-1)!);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({ path: "/api/admin/farmers/f1/review", method: "POST", body: { action: "approve", expected_updated_at: "2026-12-01T10:00:00Z" } });
    expect(await screen.findByRole("status")).toHaveTextContent("John Kamau: approved");
  });

  it("requires a reason to reject", async () => {
    const calls = mockApi(() => ({ body: { ...ok, status: "rejected" } }));
    const { user, onDone } = setup();
    await user.click(screen.getByRole("button", { name: "Reject" }));
    await user.click(screen.getAllByRole("button", { name: "Reject" }).at(-1)!);
    expect(screen.getByRole("alert")).toHaveTextContent("Please give the reason");
    expect(calls).toHaveLength(0);
    await user.type(screen.getByLabelText(/Reason/), "Photo is not an ID");
    await user.click(screen.getAllByRole("button", { name: "Reject" }).at(-1)!);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(calls[0]?.body).toMatchObject({ action: "reject", note: "Photo is not an ID", fields: null });
  });

  it("requires a note and at least one field to request information", async () => {
    const calls = mockApi(() => ({ body: { ...ok, status: "needs_info" } }));
    const { user, onDone } = setup();
    await user.click(screen.getByRole("button", { name: "Request info" }));
    await user.click(screen.getByRole("button", { name: "Send request" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Please say what is needed");
    await user.type(screen.getByLabelText(/Note/), "Selfie too dark");
    await user.click(screen.getByRole("button", { name: "Send request" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one");
    await user.click(screen.getByLabelText("Selfie"));
    await user.click(screen.getByRole("button", { name: "Send request" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(calls).toHaveLength(1);
    expect(calls[0]?.body).toMatchObject({ action: "request_info", note: "Selfie too dark", fields: ["selfie"] });
  });

  it("shows the conflict message and reloads when someone else changed the record", async () => {
    mockApi(() => ({ status: 409, body: { detail: { code: "conflict", message: "changed", field: null } } }));
    const { user, onConflict, onDone } = setup();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await user.click(screen.getAllByRole("button", { name: "Approve" }).at(-1)!);
    expect(await screen.findByRole("alert")).toHaveTextContent(CONFLICT);
    expect(onConflict).toHaveBeenCalled();
    expect(onDone).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("disables Approve and says why when it is not allowed", () => {
    setup({ kind: "crop", canApprove: false, approveBlockedReason: "The farmer is pending review. Approve the farmer first." });
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByText(/Approve the farmer first/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
  });

  it("shows no actions for a record that is not pending review", () => {
    setup({ canReview: false });
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });
});
