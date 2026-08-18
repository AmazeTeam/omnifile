import { useId, useState } from "react";
import { CheckIcon } from "lucide-react";

import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

interface ModelComboboxProps {
  id: string;
  /**
   * Last committed value -- what this field actually holds. Only read once,
   * to seed the internal text state on mount: this is the same
   * `defaultValue` + `key={value}`-on-the-caller contract the plain
   * `Input`s here used before (SettingsPage.tsx's `key={draft.model}`), not
   * a fully controlled value. The caller must change `key` to force a reset
   * when `value` changes for a reason other than this component's own
   * onCommit (a provider switch, MachineRecommendations' onPick).
   */
  value: string;
  /** The known catalog to list/filter. Empty is valid -- e.g. Ollama before
   * `listOllamaModels` resolves -- and just renders no dropdown. */
  options: string[];
  /**
   * Groq's catalog is closed: typing something not in `options` and
   * clicking away must restore the last valid model, never send a 404 to
   * the backend. Ollama's is open by design -- typing an uninstalled
   * model name is how MachineRecommendations/OllamaModelPicker's
   * "type it, then Download" flow works -- so there, an unmatched value
   * commits as typed instead of reverting.
   */
  strict: boolean;
  /** Fires once, on blur/Enter/selection -- never per keystroke, same as
   * the onBlur-commit pattern this replaces. */
  onCommit: (model: string) => void;
  disabled?: boolean;
  placeholder?: string;
  className?: string;
}

/**
 * An editable text field that doubles as a searchable dropdown over a known
 * model catalog -- replaces the native `<input list="...">` + `<datalist>`
 * pattern (browser-styled, no filtering control, no way to distinguish "no
 * match" from "matched the empty option"). Filtering is startsWith, not
 * substring: typing "Llama" narrows to models whose id starts with it, not
 * ones that merely contain it anywhere.
 *
 * `strict` fields refuse to commit free text: blurring or pressing Enter
 * with no catalog match snaps the field back to the last real value and
 * never calls `onCommit`, so a typo (or a stale preset that no longer
 * exists upstream) can never reach the backend as a new setting.
 */
export function ModelCombobox({
  id,
  value,
  options,
  strict,
  onCommit,
  disabled,
  placeholder,
  className,
}: ModelComboboxProps) {
  const [query, setQuery] = useState(value);
  // Deliberately separate from `query`: the input is pre-filled with the
  // current model on mount (so the field never opens blank), but opening
  // the list without having typed anything new must show every option, not
  // filter down to the one thing that happens to already be in the box.
  // Only an actual keystroke should narrow the list -- this only ever
  // diverges from `query` between a focus/open and the next keystroke.
  const [searchText, setSearchText] = useState("");
  const [open, setOpen] = useState(false);
  const [highlighted, setHighlighted] = useState(0);
  const listId = useId();

  const trimmedSearch = searchText.trim();
  const filtered = trimmedSearch
    ? options.filter((o) => o.toLowerCase().startsWith(trimmedSearch.toLowerCase()))
    : options;
  // Clamped for render, not just on keypress -- `options` can change out
  // from under an open list (the Ollama installed-models query resolving
  // after mount), which could otherwise leave `highlighted` pointing past
  // the end of a now-shorter `filtered`.
  const activeIndex = Math.min(highlighted, Math.max(filtered.length - 1, 0));

  function optionDomId(index: number) {
    return `${listId}-option-${index}`;
  }

  /** Resolves typed text against the catalog and either commits or reverts
   * -- the one place both blur and Enter-with-no-highlight funnel through,
   * so they can never disagree about what counts as a valid model. */
  function commitText(text: string) {
    const typed = text.trim();
    const exact = options.find((o) => o.toLowerCase() === typed.toLowerCase());
    if (exact) {
      setQuery(exact);
      if (exact !== value) onCommit(exact);
    } else if (!strict && typed) {
      setQuery(typed);
      if (typed !== value) onCommit(typed);
    } else {
      // No catalog match: strict fields, and an empty/whitespace-only typed
      // value on any field, revert to the last real value instead of
      // sending nonsense to the backend -- "nothing changed" per the brief.
      setQuery(value);
    }
  }

  function selectOption(option: string) {
    setQuery(option);
    setOpen(false);
    if (option !== value) onCommit(option);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        if (!open) setOpen(true);
        else setHighlighted((h) => Math.min(h + 1, Math.max(filtered.length - 1, 0)));
        break;
      case "ArrowUp":
        e.preventDefault();
        if (open) setHighlighted((h) => Math.max(h - 1, 0));
        break;
      case "Enter":
        e.preventDefault();
        if (open && filtered[activeIndex]) selectOption(filtered[activeIndex]);
        else {
          commitText(query);
          setOpen(false);
        }
        break;
      case "Escape":
        // Cancels editing (revert + close) without blurring -- Tab/click
        // elsewhere still works normally to actually leave the field. Never
        // repurposes Tab, per DESIGN_PRINCIPLES.md's "Interaction" rules.
        if (open || query !== value) {
          e.preventDefault();
          setQuery(value);
          setOpen(false);
        }
        break;
      default:
        break;
    }
  }

  return (
    <div className="relative w-full">
      <Input
        id={id}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={
          open && filtered[activeIndex] ? optionDomId(activeIndex) : undefined
        }
        autoComplete="off"
        value={query}
        placeholder={placeholder}
        disabled={disabled}
        onFocus={(e) => {
          setOpen(true);
          setHighlighted(0);
          setSearchText("");
          // Select-all on focus/click, not just caret placement: this is a
          // search-first field, not a normal text input to edit in place --
          // clicking it and immediately typing "Llama" should search from
          // scratch, not insert into the middle of whatever model was
          // already there.
          e.target.select();
        }}
        onChange={(e) => {
          setQuery(e.target.value);
          setSearchText(e.target.value);
          setOpen(true);
          setHighlighted(0);
        }}
        onKeyDown={handleKeyDown}
        onBlur={() => {
          commitText(query);
          setOpen(false);
        }}
        className={cn("h-8 text-sm", className)}
      />
      {open && options.length > 0 && (
        <div
          id={listId}
          role="listbox"
          // Never actually receives focus -- the input owns it the whole
          // time via aria-activedescendant, the standard ARIA combobox
          // pattern. tabIndex={-1} only satisfies jsx-a11y's
          // interactive-supports-focus (which flags any interactive role
          // with no focus path) without adding this to the Tab order.
          tabIndex={-1}
          // Keeps focus on the input through a mouse selection -- a plain
          // mousedown on this panel would otherwise blur the input (running
          // commitText and closing the list) before the option's onClick
          // ever fires, since blur fires synchronously on mousedown, ahead
          // of click. Same fix real combobox implementations all use.
          onMouseDown={(e) => e.preventDefault()}
          className="absolute top-full left-0 z-20 mt-1 max-h-56 w-full min-w-[220px] overflow-y-auto rounded-lg bg-popover p-1 text-popover-foreground shadow-md ring-1 ring-foreground/10"
        >
          {filtered.length === 0 ? (
            <p className="px-2 py-1.5 text-xs text-muted-foreground">
              {strict
                ? "No matching models."
                : "No installed models match -- type a name to look one up."}
            </p>
          ) : (
            filtered.map((option, index) => (
              <button
                key={option}
                type="button"
                id={optionDomId(index)}
                role="option"
                aria-selected={option === value}
                onMouseEnter={() => setHighlighted(index)}
                onClick={() => selectOption(option)}
                className={cn(
                  "flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-sm outline-hidden",
                  index === activeIndex
                    ? "bg-muted text-foreground"
                    : "text-foreground hover:bg-muted/70"
                )}
              >
                <span className="min-w-0 flex-1 truncate">{option}</span>
                {option === value && (
                  <CheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
                )}
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
