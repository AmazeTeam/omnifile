import { createHashRouter, Navigate } from "react-router-dom";

import { AppShell } from "@/app/layout/AppShell";
import { AskPage } from "@/features/ask/routes/AskPage";
import { BenchmarkPage } from "@/features/benchmark/routes/BenchmarkPage";
import { HomePage } from "@/features/home/routes/HomePage";
import { LibraryPage } from "@/features/library/routes/LibraryPage";
import { SearchPage } from "@/features/search/routes/SearchPage";
import { SettingsPage } from "@/features/settings/routes/SettingsPage";
import { BENCHMARK_ENABLED } from "@/lib/benchmark";

/**
 * Hash-based routing, not history/browser mode: a packaged Tauri app serves
 * the frontend from a custom protocol, not a real HTTP server that can be
 * configured with an SPA fallback for deep links. Hash routes work
 * unconditionally regardless of how the static bundle is served, at the
 * cost of a "#" in the (invisible, in a desktop window) address bar --
 * a fine trade for a native app with no URLs to share.
 */
export const router = createHashRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/home" replace /> },
      { path: "home", element: <HomePage /> },
      { path: "search", element: <SearchPage /> },
      { path: "ask", element: <AskPage /> },
      { path: "library", element: <LibraryPage /> },
      { path: "settings", element: <SettingsPage /> },
      // Test mode only (VITE_ENABLE_BENCHMARK) -- absent from a normal build.
      ...(BENCHMARK_ENABLED ? [{ path: "benchmark", element: <BenchmarkPage /> }] : []),
    ],
  },
]);
