import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBadge } from "./status-badge";

describe("StatusBadge", () => {
  it("renders its label and tone", () => {
    render(<StatusBadge tone="success">Backend connected</StatusBadge>);

    const badge = screen.getByText("Backend connected");
    expect(badge.closest("[data-slot='status-badge']")).toHaveAttribute("data-tone", "success");
  });
});
