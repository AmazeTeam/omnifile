import { Container, Reveal, SectionHeading } from "@/components/primitives";
import { iconFor } from "@/components/icons";
import { WHY } from "@/data/site";

export function Why() {
  return (
    <section
      id="about"
      className="scroll-mt-24 border-t border-border-subtle bg-surface-sunken py-20 sm:py-28"
    >
      <Container>
        <div className="grid gap-12 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1fr)] lg:gap-20">
          <Reveal>
            <SectionHeading
              eyebrow="Why OmniFile"
              title="Fewer files opened. More questions answered."
              lead="It is a desktop application over an index of your own documents — not a folder you hand to someone else."
            />
          </Reveal>

          <div className="grid gap-x-8 gap-y-9 sm:grid-cols-2">
            {WHY.map((w, i) => {
              const Icon = iconFor(w.icon);
              return (
                <Reveal key={w.title} delay={i * 0.06}>
                  <div>
                    <Icon className="size-5 text-primary" strokeWidth={1.75} />
                    <h3 className="mt-3.5 leading-snug font-semibold text-balance">{w.title}</h3>
                    <p className="mt-1.5 text-[0.9375rem] leading-relaxed text-text-secondary">
                      {w.body}
                    </p>
                  </div>
                </Reveal>
              );
            })}
          </div>
        </div>
      </Container>
    </section>
  );
}
