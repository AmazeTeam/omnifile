import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { highlightMatches } from "./highlight";

describe("highlightMatches", () => {
  it("wraps each matched query term in <mark>, case-insensitively", () => {
    render(<p>{highlightMatches("Vendor contracts need Renewal review.", "vendor renewal")}</p>);

    const marks = screen.getAllByText(/vendor|renewal/i, { selector: "mark" });
    expect(marks).toHaveLength(2);
    expect(marks[0]).toHaveTextContent("Vendor");
    expect(marks[1]).toHaveTextContent("Renewal");
  });

  it("returns the text unmodified when the query is empty", () => {
    render(<p>{highlightMatches("plain text", "   ")}</p>);
    expect(screen.queryByText("plain text")).toBeInTheDocument();
    expect(document.querySelector("mark")).toBeNull();
  });

  it("escapes regex-special characters in the query instead of throwing", () => {
    expect(() => render(<p>{highlightMatches("Section 9(a) applies.", "9(a)")}</p>)).not.toThrow();
    expect(screen.getByText("9(a)", { selector: "mark" })).toBeInTheDocument();
  });
});
