# Branding assets — single source of truth

Every OmniFile brand asset (logo, icon marks, wordmark lockups) lives here
and **only** here. Nothing else in the codebase should have its own copy —
import from this folder (via `index.ts`) instead of duplicating a file.

## Files

| File                           | Source                                             | Notes                                                                                                                                                            |
| ------------------------------ | -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `omnifile-logo-vertical.png`   | Copied from `Vertical_Logo.png` at the repo root   | The stacked ring-mark + wordmark lockup. Used to derive the brand color tokens in `src/index.css` (see that file's header comment for the exact sampled values). |
| `omnifile-logo-horizontal.png` | Copied from `Horizontal_Logo.png` at the repo root | The side-by-side ring-mark + wordmark lockup — same mark and wordmark treatment as the vertical lockup, laid out horizontally. Used in the nav rail.             |
| `omnifile-icon.png`            | The ring mark alone, no wordmark                   | Used standalone where the wordmark would be redundant with nearby text -- e.g. Home's hero, which has "OmniFile" in the page itself.                             |

## Adding a new variant

If an icon-only mark or a monochrome/reversed version shows up later, add
it here with a descriptive name (`omnifile-mark.svg`, ...) and export it
from `index.ts`. Don't copy it into `public/`, `src-tauri/icons/`, or
anywhere else by hand — generated derivatives (favicon, Tauri app icons)
should be _built from_ this folder when that work happens (see
`docs/ENGINEERING_TASKS.md`), not maintained as separate manual copies.
