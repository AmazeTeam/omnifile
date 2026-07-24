import { isTauri } from "@tauri-apps/api/core";

import { tauriPlatform } from "./tauri";
import { webPlatform } from "./web";

export * from "./types";

/**
 * The one place feature code should get a PlatformAdapter from. Resolved
 * once, at module load, from the actual runtime rather than a build flag --
 * the same bundle can in principle run in either environment.
 */
export const platform = isTauri() ? tauriPlatform : webPlatform;
