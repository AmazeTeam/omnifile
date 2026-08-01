import * as React from "react";
import { useNavigate } from "react-router-dom";
import { AskIcon, HomeNavIcon, LibraryIcon, SearchIcon, SettingsIcon } from "@/app/nav-icons";

import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from "@/components/ui/command";
import { useUIStore } from "@/state/ui-store";

/**
 * Global command palette foundation: the open/close plumbing and keyboard
 * shortcut, plus navigation as the one command set we can wire honestly
 * today. Searching *content* (files, answers) belongs here eventually, but
 * that needs the search API this scaffold explicitly doesn't assume yet --
 * see lib/api/README.md.
 */
export function CommandPalette() {
  const open = useUIStore((s) => s.commandPaletteOpen);
  const setOpen = useUIStore((s) => s.setCommandPaletteOpen);
  const navigate = useNavigate();

  React.useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen(!open);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, setOpen]);

  const go = (path: string) => {
    navigate(path);
    setOpen(false);
  };

  return (
    <CommandDialog open={open} onOpenChange={setOpen}>
      <CommandInput placeholder="Jump to…" />
      <CommandList>
        <CommandEmpty>No matches.</CommandEmpty>
        <CommandGroup heading="Go to">
          <CommandItem onSelect={() => go("/home")}>
            <HomeNavIcon />
            Home
          </CommandItem>
          <CommandItem onSelect={() => go("/search")}>
            <SearchIcon />
            Search
          </CommandItem>
          <CommandItem onSelect={() => go("/ask")}>
            <AskIcon />
            Ask
          </CommandItem>
          <CommandItem onSelect={() => go("/library")}>
            <LibraryIcon />
            Library
          </CommandItem>
          <CommandItem onSelect={() => go("/settings")}>
            <SettingsIcon />
            Settings
          </CommandItem>
        </CommandGroup>
      </CommandList>
      <div className="flex items-center justify-end gap-1 border-t border-border-subtle px-3 py-2">
        <CommandShortcut>Esc to close</CommandShortcut>
      </div>
    </CommandDialog>
  );
}
