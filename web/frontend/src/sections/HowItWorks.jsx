import { Container, Reveal, SectionHeading } from "@/components/primitives";
import { STEPS } from "@/data/site";

export function HowItWorks() {
  return (
    <section
      id="how-it-works"
      className="scroll-mt-24 border-t border-border-subtle bg-surface-sunken py-20 sm:py-28"
    >
      <Container>
        <Reveal>
          <SectionHeading
            eyebrow="How it works"
            title="Four steps, then you just ask"
            lead="The slow part happens once, in the background. Asking stays fast however large the library gets."
            align="center"
          />
        </Reveal>

        <ol className="mt-14 grid gap-8 sm:grid-cols-2 lg:grid-cols-4 lg:gap-6">
          {STEPS.map((s, i) => (
            <Reveal key={s.n} delay={i * 0.07}>
              <li className="relative">
                {/* The connector belongs to the step it leaves, and only on the
                    row where the steps are actually side by side. */}
                {i < STEPS.length - 1 && (
                  <span
                    className="absolute top-[18px] left-[calc(2.75rem)] hidden h-px w-[calc(100%-2rem)] bg-gradient-to-r from-border to-transparent lg:block"
                    aria-hidden="true"
                  />
                )}
                <span className="inline-flex size-9 items-center justify-center rounded-full border border-border bg-surface font-mono text-[0.72rem] font-semibold text-primary">
                  {s.n}
                </span>
                <h3 className="mt-4 text-[1.0625rem] font-semibold">{s.title}</h3>
                <p className="mt-2 text-[0.9375rem] leading-relaxed text-text-secondary text-pretty">
                  {s.body}
                </p>
              </li>
            </Reveal>
          ))}
        </ol>
      </Container>
    </section>
  );
}
