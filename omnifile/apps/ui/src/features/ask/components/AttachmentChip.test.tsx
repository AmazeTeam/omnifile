import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import type { Attachment } from "@/features/ask/state/attachments-store";
import { AttachmentChip } from "./AttachmentChip";

function renderChip(attachment: Attachment, overrides: { onIndex?: () => void; onRemove?: () => void } = {}) {
  return render(
    <TooltipProvider>
      <AttachmentChip attachment={attachment} onRemove={overrides.onRemove ?? vi.fn()} onIndex={overrides.onIndex ?? vi.fn()} />
    </TooltipProvider>
  );
}

const baseAttachment: Attachment = {
  id: "a1",
  path: "C:\\docs\\report.pdf",
  name: "report.pdf",
  isFolder: false,
  status: "resolved",
  jobIds: ["job-1"],
  docCount: 1,
};

describe("AttachmentChip", () => {
  it("an indexed file shows no 'not indexed' label and no Index button", () => {
    renderChip(baseAttachment);
    expect(screen.queryByText("not indexed")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /index/i })).not.toBeInTheDocument();
  });

  it("an unindexed file is clearly marked 'not indexed' and offers 'Index file'", () => {
    renderChip({ ...baseAttachment, isFolder: false, jobIds: [], docCount: 0 });
    expect(screen.getByText("not indexed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Index file" })).toBeInTheDocument();
  });

  it("an unindexed folder offers 'Index folder', not 'Index file'", () => {
    renderChip({ ...baseAttachment, isFolder: true, jobIds: [], docCount: 0 });
    expect(screen.getByText("not indexed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Index folder" })).toBeInTheDocument();
  });

  it("clicking Index calls onIndex", async () => {
    const onIndex = vi.fn();
    const user = userEvent.setup();
    renderChip({ ...baseAttachment, jobIds: [], docCount: 0 }, { onIndex });

    await user.click(screen.getByRole("button", { name: "Index file" }));

    expect(onIndex).toHaveBeenCalledTimes(1);
  });

  it("shows an 'indexing…' state with no Index button while a run is in progress", () => {
    renderChip({ ...baseAttachment, status: "indexing", jobIds: [], docCount: 0 });
    expect(screen.getByText("indexing…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /index/i })).not.toBeInTheDocument();
  });

  it("a resolving chip shows neither doc count nor the not-indexed/Index UI yet", () => {
    renderChip({ ...baseAttachment, status: "resolving", jobIds: [], docCount: 0 });
    expect(screen.queryByText("not indexed")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /index/i })).not.toBeInTheDocument();
  });

  it("clicking remove calls onRemove", async () => {
    const onRemove = vi.fn();
    const user = userEvent.setup();
    renderChip(baseAttachment, { onRemove });

    await user.click(screen.getByRole("button", { name: "Remove report.pdf" }));

    expect(onRemove).toHaveBeenCalledTimes(1);
  });
});
