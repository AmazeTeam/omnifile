import * as React from "react";
import { SearchIcon, XIcon } from "lucide-react";

import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";

interface SearchFieldProps extends Omit<React.ComponentProps<"input">, "onChange" | "value"> {
  value: string;
  onValueChange: (value: string) => void;
  /** Optional trailing hint, e.g. a keyboard shortcut badge ("/" or "⌘K"). */
  hint?: React.ReactNode;
}

/**
 * The in-page search input (Search screen, Library filter) -- distinct from
 * the global command palette, though both are keyboard-reachable.
 */
export function SearchField({
  value,
  onValueChange,
  hint,
  placeholder = "Search…",
  className,
  ...props
}: SearchFieldProps) {
  return (
    <InputGroup className={className}>
      <InputGroupAddon>
        <SearchIcon aria-hidden="true" />
      </InputGroupAddon>
      <InputGroupInput
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        placeholder={placeholder}
        role="searchbox"
        {...props}
      />
      <InputGroupAddon align="inline-end">
        {value ? (
          <InputGroupButton aria-label="Clear search" onClick={() => onValueChange("")}>
            <XIcon aria-hidden="true" />
          </InputGroupButton>
        ) : (
          hint
        )}
      </InputGroupAddon>
    </InputGroup>
  );
}
