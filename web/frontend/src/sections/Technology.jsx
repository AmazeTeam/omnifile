import { Container, Reveal, SectionHeading } from "@/components/primitives";
import { ENGINEERING_NOTES, TECH_GROUPS } from "@/data/site";

/**
 * The section a technical reader will stop on.
 *
 * Deliberately not a wall of logos: a logo grid proves nothing about how a
 * system is put together. The stack is stated plainly, and the four notes
 * beside it name decisions that are visible in the repository — which is the
 * actual evidence of engineering.
 */
export function Technology() {
  return (
    <section id="technology" className="scroll-mt-24 border-t border-border-subtle py-20 sm:py-28">
      <Container>
        <Reveal>
          <SectionHeading
            eyebrow="Technology"
            title="The engineering underneath"
            lead="A local FastAPI backend, one PostgreSQL database, and a retrieval stack assembled from parts chosen for specific reasons."
          />
        </Reveal>

        <div className="mt-14 grid gap-12 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:gap-16">
          <div className="space-y-8">
            {TECH_GROUPS.map((g, gi) => (
              <Reveal key={g.group} delay={gi * 0.05}>
                <div>
                  <h3 className="font-mono text-[0.7rem] tracking-[0.14em] text-text-tertiary uppercase">
                    {g.group}
                  </h3>
                  <dl className="mt-3 divide-y divide-[var(--border-subtle)] border-t border-border-subtle">
                    {g.items.map((it) => (
                      <div key={it.name} className="flex items-baseline gap-4 py-2.5">
                        <dt className="font-medium">{it.name}</dt>
                        <dd className="ml-auto text-right text-[0.8125rem] text-text-secondary">
                          {it.note}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              </Reveal>
            ))}
          </div>

          <div className="space-y-4">
            {ENGINEERING_NOTES.map((n, i) => (
              <Reveal key={n.title} delay={i * 0.06}>
                <div className="rounded-[var(--radius-lg)] border border-border bg-surface p-6">
                  <h3 className="flex items-start gap-3 leading-snug font-semibold">
                    <span
                      className="mt-[7px] size-1.5 shrink-0 rounded-full bg-accent"
                      aria-hidden="true"
                    />
                    {n.title}
                  </h3>
                  <p className="mt-2 pl-[18px] text-[0.9375rem] leading-relaxed text-text-secondary">
                    {n.body}
                  </p>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </Container>
    </section>
  );
}
