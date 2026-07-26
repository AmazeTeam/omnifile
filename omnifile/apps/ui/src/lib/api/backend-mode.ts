import { create } from "zustand";
import { persist } from "zustand/middleware";

/**
 * The one place that decides which backend origin every real-*.ts file talks
 * to. Previously each real-*.ts file independently hardcoded its own
 * `http://127.0.0.1:8000` fallback -- this replaces all of those with a
 * single resolver, so switching modes is one toggle, not N files.
 *
 * Desktop: apps/api, default http://127.0.0.1:8000 (VITE_API_BASE_URL can
 * still override this, e.g. for a non-default port).
 * Cloud: apps/api_cloud, default http://localhost:8001 (VITE_CLOUD_BASE_URL
 * can override).
 *
 * Persisted (not just in-memory) so the choice survives a reload/relaunch,
 * same pattern as useUIStore/useLibraryStore.
 */
interface BackendModeState {
  cloudModeEnabled: boolean;
  setCloudModeEnabled: (enabled: boolean) => void;
}

export const useBackendModeStore = create<BackendModeState>()(
  persist(
    (set) => ({
      cloudModeEnabled: false,
      setCloudModeEnabled: (enabled) => set({ cloudModeEnabled: enabled }),
    }),
    { name: "omnifile-backend-mode" }
  )
);

const DESKTOP_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";
const CLOUD_BASE_URL = import.meta.env.VITE_CLOUD_BASE_URL ?? "http://localhost:8001";

/** Non-reactive read for use outside React components (plain fetch helpers
 * in real-*.ts files, which aren't hooks and can't call useBackendModeStore
 * as a hook). Reads the same persisted store's current value. */
export function getApiBaseUrl(): string {
  return useBackendModeStore.getState().cloudModeEnabled ? CLOUD_BASE_URL : DESKTOP_BASE_URL;
}

/**
 * Credentials mode for calls to whichever backend is active.
 *
 * Cloud needs "include": its session cookie must ride along on a
 * cross-origin request, and apps/api_cloud sets allow_credentials=True to
 * match. Desktop must NOT use it: apps/api has no cookies or session at all
 * and deliberately leaves allow_credentials unset (default False), and the
 * CORS spec rejects the response outright when the request's credentials
 * mode is "include" but Access-Control-Allow-Credentials isn't "true" --
 * regardless of whether any cookie actually exists. Sending it
 * unconditionally therefore broke every desktop Search/Ask with
 * "The value of the 'Access-Control-Allow-Credentials' header is ''".
 */
export function getFetchCredentials(): RequestCredentials {
  return useBackendModeStore.getState().cloudModeEnabled ? "include" : "same-origin";
}

/** Reactive read for components that need to re-render on mode change. */
export function useApiBaseUrl(): string {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  return cloudModeEnabled ? CLOUD_BASE_URL : DESKTOP_BASE_URL;
}
