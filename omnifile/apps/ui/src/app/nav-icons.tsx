import {
  FlaskConicalIcon,
  HomeIcon as Home,
  LibraryBigIcon,
  MessageCircleIcon,
  SearchIcon as Search,
  Settings2Icon,
} from "lucide-react";

/**
 * One place to name the icon for each top-level surface, so the nav rail
 * and the command palette (and anything added later) can't drift.
 */
export const HomeNavIcon = Home;
export const SearchIcon = Search;
export const AskIcon = MessageCircleIcon;
export const LibraryIcon = LibraryBigIcon;
export const SettingsIcon = Settings2Icon;
// Test-mode only (see lib/benchmark.ts).
export const BenchmarkIcon = FlaskConicalIcon;
