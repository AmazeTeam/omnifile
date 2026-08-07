import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Check } from "lucide-react";

import { AppPreview } from "@/components/AppPreview";
import { Button, Container, DownloadButton } from "@/components/primitives";
import { WindowFrame } from "@/components/WindowFrame";
import { DOWNLOAD, HERO } from "@/data/site";

export function Hero() {
  const reduced = useReducedMotion();
  const rise = (delay) =>
    reduced
      ? {}
      : {
          initial: { opacity: 0, y: 18 },
          animate: { opacity: 1, y: 0 },
          transition: { duration: 0.55, delay, ease: [0.2, 0, 0, 1] },
        };

  return (
    <section id="top" className="relative overflow-hidden pt-28 pb-16 sm:pt-36 sm:pb-24">
      {/* One brand wash and a hairline grid — the only two decorative layers on
          the page, both derived from the logo's own colours. */}
      <div
        className="pointer-events-none absolute inset-0 -z-10"
        style={{ background: "var(--brand-wash)" }}
        aria-hidden="true"
      />
      <div className="grid-hairline pointer-events-none absolute inset-0 -z-10" aria-hidden="true" />

      <Container>
        <div className="mx-auto max-w-3xl text-center">
          <motion.div {...rise(0)}>
            <span className="inline-flex items-center gap-2 rounded-full border border-border bg-surface/70 px-3 py-1 text-[0.72rem] font-medium tracking-wide text-text-secondary backdrop-blur">
              <span className="size-1.5 rounded-full bg-accent" aria-hidden="true" />
              {HERO.eyebrow}
            </span>
          </motion.div>

          <motion.h1
            {...rise(0.06)}
            className="mt-6 text-[clamp(2.5rem,6.4vw,4.25rem)] leading-[1.04] font-semibold tracking-[-0.032em] text-balance"
          >
            {HERO.headline[0]}
            <br />
            <span className="text-brand-sweep">{HERO.headline[1]}</span>
          </motion.h1>

          <motion.p
            {...rise(0.12)}
            className="mx-auto mt-6 max-w-2xl text-[1.0625rem] leading-relaxed text-text-secondary text-pretty sm:text-[1.125rem]"
          >
            {HERO.sub}
          </motion.p>

          <motion.div
            {...rise(0.18)}
            className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row"
          >
            <DownloadButton download={DOWNLOAD} size="lg" />
            <Button as="a" href="#features" variant="secondary" size="lg" className="group">
              Explore features
              <ArrowRight className="size-4 transition-transform duration-[var(--duration-base)] ease-[var(--ease-standard)] group-hover:translate-x-0.5" />
            </Button>
          </motion.div>

          <motion.ul
            {...rise(0.24)}
            className="mt-8 flex flex-wrap items-center justify-center gap-x-6 gap-y-2.5 text-[0.8125rem] text-text-secondary"
          >
            {HERO.points.map((p) => (
              <li key={p} className="flex items-center gap-1.5">
                <Check className="size-3.5 shrink-0 text-[var(--color-success-500)]" strokeWidth={2.5} />
                {p}
              </li>
            ))}
          </motion.ul>
        </div>

        <motion.div
          {...(reduced
            ? {}
            : {
                initial: { opacity: 0, y: 34 },
                animate: { opacity: 1, y: 0 },
                transition: { duration: 0.7, delay: 0.28, ease: [0.2, 0, 0, 1] },
              })}
          className="mx-auto mt-14 max-w-5xl sm:mt-20"
        >
          <WindowFrame>
            <div className="h-[380px] sm:h-[440px]">
              <AppPreview />
            </div>
          </WindowFrame>
        </motion.div>
      </Container>
    </section>
  );
}
