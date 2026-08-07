import { Container, Reveal, SectionHeading } from "@/components/primitives";
import { iconFor } from "@/components/icons";
import { FEATURES } from "@/data/site";

export function Features() {
  return (
    <section id="features" className="scroll-mt-24 border-t border-border-subtle py-20 sm:py-28">
      <Container>
        <Reveal>
          <SectionHeading
            eyebrow="Features"
            title="What it actually does"
            lead="Each of these is implemented today. Where a capability has a caveat, it is stated rather than rounded up."
            align="center"
          />
        </Reveal>

        <div className="mt-14 grid gap-px overflow-hidden rounded-[var(--radius-xl)] border border-border bg-border sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f, i) => {
            const Icon = iconFor(f.icon);
            return (
              <Reveal key={f.title} delay={(i % 3) * 0.05}>
                {/* A hairline grid rather than six floating cards: the gap IS
                    the border, so the block reads as one surface. */}
                <div className="group h-full bg-surface p-7 transition-colors duration-[var(--duration-base)] ease-[var(--ease-standard)] hover:bg-surface-sunken">
                  <span className="inline-flex size-10 items-center justify-center rounded-[var(--radius-md)] border border-border bg-surface-sunken text-primary transition-colors duration-[var(--duration-base)] group-hover:border-[color-mix(in_oklch,var(--border)_50%,var(--primary))] group-hover:bg-surface">
                    <Icon className="size-[18px]" strokeWidth={1.75} />
                  </span>

                  <h3 className="mt-5 text-[1.0625rem] leading-snug font-semibold">{f.title}</h3>
                  <p className="mt-2.5 text-[0.9375rem] leading-relaxed text-text-secondary">
                    {f.body}
                  </p>
                  <p className="mt-3 border-t border-border-subtle pt-3 text-[0.8125rem] leading-relaxed text-text-tertiary">
                    {f.detail}
                  </p>
                </div>
              </Reveal>
            );
          })}
        </div>
      </Container>
    </section>
  );
}
