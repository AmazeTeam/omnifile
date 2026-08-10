import { useState } from "react";
import { motion, useReducedMotion } from "framer-motion";

import { Container, Reveal, SectionHeading } from "@/components/primitives";
import { WindowFrame } from "@/components/WindowFrame";
import { CitationPreview, OrganizePreview, SearchPreview } from "@/components/SurfacePreviews";

const SURFACES = [
  {
    id: "search",
    tab: "Search",
    title: "Two retrievers, one ranking",
    body: "Meaning and exact terms are searched in parallel, then fused. Every hit shows the file, the page, and the passage that matched.",
    render: SearchPreview,
  },
  {
    id: "citation",
    tab: "Citations",
    title: "Land on the sentence, not the file",
    body: "A citation opens the page it came from, rendered, with the passage highlighted — so a claim takes seconds to verify.",
    render: CitationPreview,
  },
  {
    id: "organize",
    tab: "Organize",
    title: "A plan you approve, not a change you discover",
    body: "Folders are proposed from what each document is about. Nothing moves until you apply it, and undo restores the original layout.",
    render: OrganizePreview,
  },
];

export function Showcase() {
  const [active, setActive] = useState(SURFACES[0].id);
  const reduced = useReducedMotion();
  const current = SURFACES.find((s) => s.id === active) ?? SURFACES[0];
  const Panel = current.render;

  return (
    <section id="product" className="scroll-mt-24 border-t border-border-subtle py-20 sm:py-28">
      <Container>
        <Reveal>
          <SectionHeading
            eyebrow="The product"
            title="Built to be checked, not just trusted"
            lead="Three surfaces do the work: find the passage, verify it at the source, and keep the folder in order."
            align="center"
          />
        </Reveal>

        <Reveal delay={0.05}>
          <div className="mt-10 flex justify-center">
            <div
              role="tablist"
              aria-label="Product surfaces"
              className="inline-flex gap-1 rounded-[var(--radius-lg)] border border-border bg-surface p-1"
            >
              {SURFACES.map((s) => (
                <button
                  key={s.id}
                  role="tab"
                  aria-selected={active === s.id}
                  onClick={() => setActive(s.id)}
                  className={
                    "rounded-[var(--radius-md)] px-4 py-2 text-[0.875rem] font-medium " +
                    "transition-colors duration-[var(--duration-base)] ease-[var(--ease-standard)] " +
                    (active === s.id
                      ? "bg-primary text-primary-foreground"
                      : "text-text-secondary hover:bg-surface-sunken hover:text-foreground")
                  }
                >
                  {s.tab}
                </button>
              ))}
            </div>
          </div>
        </Reveal>

        <Reveal delay={0.1}>
          <div className="mt-10 grid items-center gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.45fr)] lg:gap-14">
            <div className="order-2 lg:order-1">
              <motion.div
                key={current.id}
                initial={reduced ? false : { opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35, ease: [0.2, 0, 0, 1] }}
              >
                <h3 className="text-[1.5rem] leading-snug font-semibold tracking-[-0.018em] text-balance">
                  {current.title}
                </h3>
                <p className="mt-3 leading-relaxed text-text-secondary text-pretty">
                  {current.body}
                </p>
              </motion.div>
            </div>

            <div className="order-1 lg:order-2">
              <motion.div
                key={`${current.id}-panel`}
                initial={reduced ? false : { opacity: 0, scale: 0.985 }}
                animate={{ opacity: 1, scale: 1 }}
                transition={{ duration: 0.4, ease: [0.2, 0, 0, 1] }}
              >
                <WindowFrame title={`OmniFile — ${current.tab}`}>
                  <div className="h-[340px] sm:h-[400px]">
                    <Panel />
                  </div>
                </WindowFrame>
              </motion.div>
            </div>
          </div>
        </Reveal>
      </Container>
    </section>
  );
}
