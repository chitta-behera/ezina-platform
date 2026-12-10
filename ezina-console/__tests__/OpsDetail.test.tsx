import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { CropDetailView, DiffTable } from "@/components/ops/CropDetailView";
import { CropQueue } from "@/components/ops/CropQueue";
import { FarmerDetailView } from "@/components/ops/FarmerDetailView";
import { FilePreview } from "@/components/ops/FilePreview";
import { VerificationPanel } from "@/components/ops/VerificationPanel";
import { cropDetail, cropListRow, farmerDetail } from "./fixtures";
import { mockApi } from "./mockApi";

describe("VerificationPanel", () => {
  it("compares the entered and extracted names and shows the selfie next to the ID photo", async () => {
    const user = userEvent.setup();
    render(<VerificationPanel farmer={farmerDetail()} />);
    expect(screen.getByText("John Kamau")).toBeInTheDocument();
    expect(screen.getByText("JOHN K KAMAU")).toBeInTheDocument();
    expect(screen.getByText(/Name: Partial/)).toBeInTheDocument();
    expect(screen.getByText(/Face: Mismatch/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "ID photo" })).toHaveAttribute("src", expect.stringContaining("/identity/i1"));
    expect(screen.getByRole("img", { name: "Selfie" })).toHaveAttribute("src", expect.stringContaining("/identity/i2"));
    await user.click(screen.getByRole("button", { name: "Enlarge Selfie" }));
    expect(within(screen.getByRole("dialog", { name: "Selfie" })).getByRole("img")).toBeInTheDocument();
  });
});

describe("FilePreview", () => {
  it("embeds a PDF and offers anything else as a download", () => {
    render(
      <>
        <FilePreview file={{ url: "/a.pdf", preview: "pdf", expires_at: 1 }} label="Certificate" />
        <FilePreview file={{ url: "/b.bin", preview: "download", expires_at: 1 }} label="Other file" />
      </>,
    );
    expect(screen.getByTitle("Certificate").tagName).toBe("IFRAME");
    expect(screen.getByRole("link", { name: "Download Other file" })).toHaveAttribute("href", "/b.bin");
  });
});

describe("FarmerDetailView", () => {
  it("shows the details, the organisation, documents and the history with the notification state", async () => {
    mockApi(() => ({
      body: farmerDetail({
        organization: { org_name: "Njoro Dairy Coop", legal_structure: "cooperative_society", registration_number: "CS/1", member_count: 120, applicant_role: "Chairperson" },
        review_history: [{ id: "r1", action: "request_info", note: "Selfie too dark", requested_fields: ["selfie"], ops_user_id: "u1", ops_user_name: "Olive Ops", at: "2026-12-02T00:00:00Z", notification: { id: "n1", status: "sent", result: "sent:template", attempts: 1, last_error: null, next_attempt_at: null, sent_at: null } }],
      }),
    }));
    render(<FarmerDetailView id="f1" />);
    expect(await screen.findByText("Njoro Dairy Coop")).toBeInTheDocument();
    expect(screen.getByTitle("Registration certificate")).toBeInTheDocument();
    expect(screen.getByText(/Asked for information/)).toBeInTheDocument();
    expect(screen.getByText(/by Olive Ops/)).toBeInTheDocument();
    expect(screen.getByText("Update: Selfie")).toBeInTheDocument();
    expect(screen.getByText("WhatsApp message sent")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });
});

describe("Crops", () => {
  it("crop detail: approve blocked while the farmer isn't approved, the map and the diff since approval", async () => {
    mockApi(() => ({ body: cropDetail({ can_approve: false, approve_blocked_reason: "The farmer is pending review. Approve the farmer first." }) }));
    render(<CropDetailView id="c1" />);
    expect(await screen.findByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByTitle("Field location")).toHaveAttribute("src", expect.stringContaining("marker=-0.3%2C35.9"));
    expect(screen.getByText("Changed since the last approval")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Area" })).toBeInTheDocument();
  });

  it("the diff table lists before and after", () => {
    render(<DiffTable version={1} changes={[{ field: "sale_qty_value", label: "Quantity for sale", before: 10, after: 15 }]} />);
    const row = screen.getByText("Quantity for sale").closest("tr")!;
    expect(within(row).getByText("10")).toBeInTheDocument();
    expect(within(row).getByText("15")).toBeInTheDocument();
  });

  it("no diff section for a first version", async () => {
    mockApi(() => ({ body: cropDetail({ version: 1 }) }));
    render(<CropDetailView id="c1" />);
    await screen.findByText("Field location");
    expect(screen.queryByText("Changed since the last approval")).not.toBeInTheDocument();
  });

  it("crop queue shows the farmer's status and flags crops that can't be approved yet", async () => {
    mockApi((url) => {
      if (url.pathname.endsWith("/counts")) return { body: { draft: 0, pending_review: 1, needs_info: 0, approved: 0, rejected: 0, all: 1 } };
      if (url.pathname.endsWith("/crop-catalog")) return { body: { crops: [{ id: "maize", name: "Maize" }], varieties: [] } };
      return { body: { total: 1, limit: 25, offset: 0, items: [cropListRow({ can_approve: false, approve_blocked_reason: "Approve the farmer first.", farmer: { ...cropListRow().farmer, status: "pending_review" } })] } };
    });
    render(<CropQueue />);
    const row = (await screen.findByRole("link", { name: "Maize" })).closest("tr")!;
    expect(within(row).getByText("H614 · v2")).toBeInTheDocument();
    expect(within(row).getByText("Can't approve yet")).toHaveAttribute("title", "Approve the farmer first.");
    expect(within(row).getAllByText("Pending review")).toHaveLength(2);
    expect(within(row).getByText("1,800 kg / 1,350 kg")).toBeInTheDocument();
  });
});
