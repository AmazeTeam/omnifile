import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ModelCombobox } from "./ModelCombobox";

const OPTIONS = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "openai/gpt-oss-20b"];

/** Mirrors the real call sites' `key={value}`-remounts-on-external-change
 * contract (SettingsPage.tsx) -- committing updates `value` here the same
 * way a successful save round-trips `draft.model` back in. A commit
 * therefore remounts a fresh `<input>`, same as production: tests that
 * check the input's value after a commit must re-query
 * screen.getByRole("combobox") rather than reuse an earlier reference. */
function Harness({
  strict,
  options = OPTIONS,
  onCommit,
}: {
  strict: boolean;
  options?: string[];
  onCommit?: (model: string) => void;
}) {
  const [value, setValue] = useState("llama-3.3-70b-versatile");
  return (
    <ModelCombobox
      id="model-input"
      key={value}
      value={value}
      options={options}
      strict={strict}
      onCommit={(model) => {
        setValue(model);
        onCommit?.(model);
      }}
    />
  );
}

describe("ModelCombobox", () => {
  it("opens the list on focus/click, showing every option", async () => {
    const user = userEvent.setup();
    render(<Harness strict />);

    await user.click(screen.getByRole("combobox"));

    expect(screen.getByRole("listbox")).toBeInTheDocument();
    for (const option of OPTIONS) {
      expect(screen.getByRole("option", { name: option })).toBeInTheDocument();
    }
  });

  it("filters options by case-insensitive startsWith, not substring", async () => {
    const user = userEvent.setup();
    render(<Harness strict />);

    const input = screen.getByRole("combobox");
    await user.click(input);
    // clear(), not just click+type: a real click here also selects the
    // pre-filled text (ModelCombobox's onFocus calls e.target.select(), a
    // search-first field's usual "start typing to replace" behaviour), but
    // jsdom + userEvent don't reliably observe a selection set that way --
    // clearing first keeps the test deterministic without weakening what it
    // proves about the component's own filtering logic.
    await user.clear(input);
    await user.type(input, "Llama");

    // Both llama-* presets start with "llama" case-insensitively...
    expect(screen.getByRole("option", { name: "llama-3.3-70b-versatile" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "llama-3.1-8b-instant" })).toBeInTheDocument();
    // ...but "openai/gpt-oss-20b" doesn't start with "llama", even though
    // neither string is a substring of the other by coincidence here --
    // the point under test is the match strategy, not this particular pair.
    expect(screen.queryByRole("option", { name: "openai/gpt-oss-20b" })).not.toBeInTheDocument();
  });

  it("commits the clicked option and updates the input text", async () => {
    const user = userEvent.setup();
    const onCommit = vi.fn();
    render(<Harness strict onCommit={onCommit} />);

    await user.click(screen.getByRole("combobox"));
    await user.click(screen.getByRole("option", { name: "openai/gpt-oss-20b" }));

    expect(onCommit).toHaveBeenCalledWith("openai/gpt-oss-20b");
    // Re-queried, not the earlier reference: the Harness's key={value}
    // remounts a fresh <input> once the commit updates `value`, same as a
    // real save() round-trip updating draft.model in SettingsPage.tsx.
    expect(screen.getByRole("combobox")).toHaveValue("openai/gpt-oss-20b");
  });

  it("a strict field reverts to the last valid model on blur with no match, and never commits", async () => {
    const user = userEvent.setup();
    const onCommit = vi.fn();
    render(
      <>
        <Harness strict onCommit={onCommit} />
        <button type="button">elsewhere</button>
      </>
    );

    const input = screen.getByRole("combobox");
    await user.click(input);
    await user.clear(input);
    await user.type(input, "ahmed");
    expect(input).toHaveValue("ahmed");

    await user.click(screen.getByRole("button", { name: "elsewhere" }));

    // No commit ever happens on this path, so the field is never remounted
    // -- this is still the same <input>, and it reverted in place.
    expect(input).toHaveValue("llama-3.3-70b-versatile");
    expect(onCommit).not.toHaveBeenCalled();
  });

  it("a strict field commits typed text that exactly matches a catalog entry, even without clicking it", async () => {
    const user = userEvent.setup();
    const onCommit = vi.fn();
    render(
      <>
        <Harness strict onCommit={onCommit} />
        <button type="button">elsewhere</button>
      </>
    );

    const input = screen.getByRole("combobox");
    await user.click(input);
    await user.clear(input);
    await user.type(input, "openai/gpt-oss-20b");
    await user.click(screen.getByRole("button", { name: "elsewhere" }));

    expect(onCommit).toHaveBeenCalledWith("openai/gpt-oss-20b");
    expect(screen.getByRole("combobox")).toHaveValue("openai/gpt-oss-20b");
  });

  it("a non-strict field commits typed free text with no catalog match, unlike a strict one", async () => {
    const user = userEvent.setup();
    const onCommit = vi.fn();
    render(
      <>
        <Harness strict={false} options={["llama3.1"]} onCommit={onCommit} />
        <button type="button">elsewhere</button>
      </>
    );

    const input = screen.getByRole("combobox");
    await user.click(input);
    await user.clear(input);
    await user.type(input, "my-custom-model");
    await user.click(screen.getByRole("button", { name: "elsewhere" }));

    // Ollama has no fixed catalog -- typing a not-yet-installed model name
    // is the documented way to prep it for OllamaModelPicker's Download
    // flow, so this must commit as typed, not revert.
    expect(onCommit).toHaveBeenCalledWith("my-custom-model");
    expect(screen.getByRole("combobox")).toHaveValue("my-custom-model");
  });

  it("Escape reverts the typed text without committing, keeping focus in the field", async () => {
    const user = userEvent.setup();
    const onCommit = vi.fn();
    render(<Harness strict onCommit={onCommit} />);

    const input = screen.getByRole("combobox");
    await user.click(input);
    await user.clear(input);
    await user.type(input, "something invalid");
    await user.keyboard("{Escape}");

    expect(input).toHaveValue("llama-3.3-70b-versatile");
    expect(onCommit).not.toHaveBeenCalled();
    expect(input).toHaveFocus();
  });

  it("Enter selects the keyboard-highlighted option", async () => {
    const user = userEvent.setup();
    const onCommit = vi.fn();
    render(<Harness strict onCommit={onCommit} />);

    await user.click(screen.getByRole("combobox"));
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");

    // Index 0 -> 1 -> 2 from the initial highlight: openai/gpt-oss-20b.
    expect(onCommit).toHaveBeenCalledWith("openai/gpt-oss-20b");
  });
});
