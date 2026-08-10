import * as React from "react";
import { SearchIcon } from "lucide-react";

import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { cn } from "@/lib/utils";

interface SearchBarProps {
  value: string;
  onValueChange: (value: string) => void;
  onEnter: () => void;
  onArrowUp: () => void;
  onArrowDown: () => void;
  /** Ctrl/Cmd+Enter -- reveal the selected result in its folder instead of opening it. */
  onRevealShortcut: () => void;
  /**
   * id of the currently-selected result row. Belongs on the input, not the
   * listbox: this is the combobox pattern -- the focused element owns
   * aria-activedescendant, announcing which option is "active" without
   * moving real DOM focus off the input.
   */
  activeDescendantId?: string;
  disabled?: boolean;
}

/**
 * The product's primary interaction surface -- deliberately larger and
 * more prominent than a generic form input (58px, not the 32px default).
 * See docs/DESIGN_PRINCIPLES.md and the approved Search Visual Language.
 * Radius/shadow match Home's search input (visual-overhaul pass) so the
 * "front door" input reads the same wherever it appears.
 */
export function SearchBar({
  value,
  onValueChange,
  onEnter,
  onArrowUp,
  onArrowDown,
  onRevealShortcut,
  activeDescendantId,
  disabled,
}: SearchBarProps) {
  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    switch (e.key) {
      case "Enter":
        e.preventDefault();
        if (e.metaKey || e.ctrlKey) onRevealShortcut();
        else onEnter();
        break;
      case "ArrowDown":
        e.preventDefault();
        onArrowDown();
        break;
      case "ArrowUp":
        e.preventDefault();
        onArrowUp();
        break;
      case "Escape":
        // First press clears the query (focus stays); second press (query
        // already empty) blurs. Never repurposes Tab -- that stays a
        // normal focus-region move. See DESIGN_PRINCIPLES.md, "Interaction".
        if (value) {
          onValueChange("");
        } else {
          e.currentTarget.blur();
        }
        break;
      default:
        break;
    }
  }

  return (
    <InputGroup
      className={cn(
        "h-[58px] rounded-2xl border-border px-1.5 shadow-[var(--shadow-md)] transition-[box-shadow,border-color] duration-base ease-standard",
        // !important: InputGroup's own base styles include dark:bg-input/30
        // (a translucent dark-mode default) among other variant-conditional
        // backgrounds, any of which otherwise wins over a plain bg-card and
        // lets the app-wide dot-grid show straight through the bar. See
        // HomePage.tsx's identical override for the same reasoning.
        "bg-card!",
        "has-[[data-slot=input-group-control]:focus-visible]:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-3 has-[[data-slot=input-group-control]:focus-visible]:ring-ring/20"
      )}
    >
      <InputGroupAddon className="pl-2.5">
        <SearchIcon className="size-5" aria-hidden="true" />
      </InputGroupAddon>
      <InputGroupInput
        id="search-input"
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Search your files…"
        aria-label="Search your files"
        role="combobox"
        aria-expanded
        aria-controls="search-results-listbox"
        aria-activedescendant={activeDescendantId}
        autoComplete="off"
        // Deliberate, not an oversight: the approved Search UX spec
        // requires the input focused the instant the screen mounts, every
        // time -- Raycast/Spotlight-style, not typical-webpage autofocus.
        // See docs/DESIGN_PRINCIPLES.md, "Search-first" / "Keyboard-first".
        // eslint-disable-next-line jsx-a11y/no-autofocus
        autoFocus
        disabled={disabled}
        className="text-lg font-semibold placeholder:font-normal placeholder:text-muted-foreground placeholder:italic"
      />
      {value && (
        <InputGroupAddon align="inline-end" className="pr-2.5">
          <kbd className="rounded-md border border-border bg-muted px-1.5 py-0.5 font-mono text-xs text-muted-foreground">
            Esc
          </kbd>
        </InputGroupAddon>
      )}
    </InputGroup>
  );
}
