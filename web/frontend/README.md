# OmniFile — website

The product site. Separate from the desktop app in every way that matters: its
own dependency tree, its own build, its own release cadence. It imports nothing
from `omnifile/apps/ui`.

```bash
pnpm install
pnpm dev      # http://localhost:5173
pnpm build    # -> dist/
```

Port 5173 rather than 1420, so the site and the desktop app can run at the same
time — which is how you check that the two still look like one product.

## Where the design comes from

The token layer in `src/index.css` is **copied from the desktop app**
(`omnifile/apps/ui/src/index.css`), which derived it by sampling the real logo:

| Token | Value | Origin |
| --- | --- | --- |
| `--color-brand-600` | `oklch(0.47 0.19 260)` | the wordmark's "Omni" blue, `#0052C2` |
| `--color-cyan-500` | `oklch(0.66 0.15 240)` | the wordmark's "File" cyan, `#0E9BE3` |

Radii, easing curves, durations, the cool-toned shadow ramp and the slate-biased
neutrals are the app's too. Light and dark both follow the system preference by
default, matching the app's `next-themes` setup.

The copy is deliberate rather than an import: the two ship separately, and a
build-time dependency between them would couple release cycles that have no
reason to be coupled. **If the app's tokens change, change them here as well.**

## Structure

```
src/
├── components/   Container, Button, Card, Reveal, Logo, ThemeToggle,
│                 WindowFrame, and the rendered product surfaces
├── sections/     One file per page section, composed in App.jsx
├── data/site.js  Every claim the site makes, in one place
└── index.css     Design tokens
```

## Two rules for changing this site

**1. `src/data/site.js` is the only place claims live.** Nothing goes in that
is not implemented in this repository — no invented statistics, users,
benchmarks, integrations or performance numbers. Each entry carries a `source`
field naming the code that backs it. Where a capability has a caveat (the
answering model is a hosted API unless pointed at a local one), the copy states
it rather than rounding up.

**2. The download button must not pretend.** There is no public build. The
control renders disabled with a "Coming soon" status and is not a link. When a
build ships, set `available: true` and a `url` in `DOWNLOAD` — `DownloadButton`
switches itself to a real anchor and nothing else needs touching.

## On the product visuals

The app screens in the hero and showcase are **rendered in HTML**, not
screenshots. There is no public build to shoot, and capturing a development
window risks putting whatever is on a developer's screen into a public page.
Rendering them instead keeps them sharp at any density, lets them follow the
visitor's theme the way the app does, and cannot leak anything.

They show real behaviour — the app's actual five destinations, the bracketed
citation markers the answering layer really emits, and file names from this
repository's own `docs/`. Replace them with real screenshots once a build is
published.
