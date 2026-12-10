import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { FarmerQueue } from "@/components/ops/FarmerQueue";
import { farmerRow } from "./fixtures";
import { mockApi } from "./mockApi";

const counts = { in_progress: 3, pending_review: 2, needs_info: 1, approved: 7, rejected: 0, all: 13 };

describe("FarmerQueue", () => {
  it("shows the tabs with counts and the queue with masked phones and check badges", async () => {
    const calls = mockApi((url) => {
      if (url.pathname.endsWith("/counts")) return { body: counts };
      return { body: { total: 2, limit: 25, offset: 0, items: [farmerRow(), farmerRow({ id: "f2", full_name: "Mary Wanjiru", name_match_status: "MISMATCH", verification_flagged: true })] } };
    });
    render(<FarmerQueue />);
    const row = (await screen.findByText("Mary Wanjiru")).closest("tr")!;
    expect(row).toHaveAttribute("data-flagged", "true");
    expect(within(row).getByText(/Name: Mismatch/)).toBeInTheDocument();
    expect(screen.getByText("John Kamau").closest("tr")).not.toHaveAttribute("data-flagged");
    expect(screen.getAllByText("+25*******678")).toHaveLength(2);
    expect(screen.queryByText("254712345678")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Pending review\s*2/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /All\s*13/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "John Kamau" })).toHaveAttribute("href", "/ops/farmers/f1");
    const list = calls.find((c) => c.path === "/api/admin/farmers")!;
    expect(list.query.get("status")).toBe("pending_review");
  });

  it("switches tab, filters and searches through the API", async () => {
    const calls = mockApi((url) => (url.pathname.endsWith("/counts") ? { body: counts } : { body: { total: 0, limit: 25, offset: 0, items: [] } }));
    const user = userEvent.setup();
    render(<FarmerQueue />);
    expect(await screen.findByText("No farmers here.")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /Needs info/ }));
    await user.click(screen.getByLabelText("Only mismatch / partial"));
    await user.type(screen.getByLabelText("Search farmers"), "0712");
    await waitFor(() => {
      const last = calls.filter((c) => c.path === "/api/admin/farmers").at(-1)!;
      expect(last.query.get("status")).toBe("needs_info");
      expect(last.query.get("flagged")).toBe("true");
      expect(last.query.get("q")).toBe("0712");
    });
  });

  it("pages through a long queue", async () => {
    const calls = mockApi((url) =>
      url.pathname.endsWith("/counts") ? { body: counts } : { body: { total: 60, limit: 25, offset: Number(url.searchParams.get("offset") ?? 0), items: [farmerRow()] } },
    );
    const user = userEvent.setup();
    render(<FarmerQueue />);
    await user.click(await screen.findByRole("button", { name: "Next" }));
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/admin/farmers").at(-1)!.query.get("offset")).toBe("25"));
  });
});
