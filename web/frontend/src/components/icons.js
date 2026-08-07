import {
  FileSearch,
  FolderTree,
  HardDrive,
  Images,
  Laptop,
  MessagesSquare,
  SearchCode,
  ShieldCheck,
  Sparkles,
  Timer,
} from "lucide-react";

/**
 * Explicit registry instead of `import * as Icons from "lucide-react"`.
 *
 * The namespace import defeats tree-shaking and pulled the entire icon set
 * into the bundle — 985 kB of JavaScript for the nine glyphs actually used.
 * Data files name an icon as a string; this maps those names to the real
 * component, and only these are bundled.
 */
export const ICONS = {
  FileSearch,
  FolderTree,
  HardDrive,
  Images,
  Laptop,
  MessagesSquare,
  SearchCode,
  ShieldCheck,
  Sparkles,
  Timer,
};

export function iconFor(name) {
  return ICONS[name] ?? Sparkles;
}
