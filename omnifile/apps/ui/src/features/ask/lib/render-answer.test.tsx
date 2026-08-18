import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderAnswerText } from "./render-answer";

/**
 * OWASP LLM10 (Improper Output Handling): the model's answer text is
 * untrusted and reaches this component verbatim (see docs/security/
 * OUTPUT_HANDLING.md). These payloads must all render as inert text --
 * never as live markup, a clickable javascript: link, or an auto-fetched
 * remote resource.
 */
describe("renderAnswerText", () => {
  it("renders <script> as inert text, never as an executable element", () => {
    const { container } = render(<div>{renderAnswerText("<script>alert(1)</script>")}</div>);

    expect(container.querySelectorAll("script")).toHaveLength(0);
    expect(container.textContent).toBe("<script>alert(1)</script>");
  });

  it("renders an onerror img payload as text, never as a real <img>", () => {
    const { container } = render(<div>{renderAnswerText("<img src=x onerror=alert(1)>")}</div>);

    expect(container.querySelectorAll("img")).toHaveLength(0);
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });

  it("never turns a markdown javascript: link into a clickable anchor", () => {
    const { container } = render(<div>{renderAnswerText("[click](javascript:alert(1))")}</div>);

    expect(container.querySelectorAll("a")).toHaveLength(0);
    expect(container.textContent).toBe("[click](javascript:alert(1))");
  });

  it("never turns a markdown image into an auto-fetched <img>", () => {
    const { container } = render(
      <div>{renderAnswerText("![x](https://attacker.invalid/SECRET)")}</div>
    );

    expect(container.querySelectorAll("img")).toHaveLength(0);
    expect(container.textContent).toBe("![x](https://attacker.invalid/SECRET)");
  });

  it("renders <iframe> as inert text, never as a live frame", () => {
    const { container } = render(
      <div>{renderAnswerText('<iframe src="https://attacker.invalid"></iframe>')}</div>
    );

    expect(container.querySelectorAll("iframe")).toHaveLength(0);
    expect(container.textContent).toBe('<iframe src="https://attacker.invalid"></iframe>');
  });

  it("holds for the full combined payload, all on one answer", () => {
    const payload = [
      "<script>alert(1)</script>",
      "<img src=x onerror=alert(1)>",
      "[click](javascript:alert(1))",
      "![x](https://attacker.invalid/SECRET)",
      '<iframe src="https://attacker.invalid"></iframe>',
    ].join("\n");

    const { container } = render(<div>{renderAnswerText(payload)}</div>);

    expect(container.querySelectorAll("script, img, iframe, a")).toHaveLength(0);
    expect(container.textContent).toContain("<script>alert(1)</script>");
    expect(container.textContent).toContain("attacker.invalid");
  });

  it("still styles the model's own [n] citation markers on otherwise-clean text", () => {
    const { container } = render(
      <div>{renderAnswerText("Renewal terms are in the lease [1] and addendum [2].")}</div>
    );

    const markers = container.querySelectorAll(".text-primary");
    expect(Array.from(markers).map((el) => el.textContent)).toEqual(["[1]", "[2]"]);
    expect(container.textContent).toBe("Renewal terms are in the lease [1] and addendum [2].");
  });
});
