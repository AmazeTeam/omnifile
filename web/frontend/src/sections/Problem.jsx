import { ArrowDown } from "lucide-react";

import { Card, Container, Reveal, SectionHeading } from "@/components/primitives";
import { PROBLEM } from "@/data/site";

export function Problem() {
  return (
    <section className="border-t border-border-subtle bg-surface-sunken py-20 sm:py-28">
      <Container>
        <Reveal>
          <SectionHeading eyebrow="The problem" title={PROBLEM.heading} lead={PROBLEM.body} />
        </Reveal>

        <div className="mt-12 grid gap-4 sm:grid-cols-3">
          {PROBLEM.pains.map((p, i) => (
            <Reveal key={p.title} delay={i * 0.06}>
              <Card className="h-full p-6">
                <span
                  className="font-mono text-[0.7rem] tracking-widest text-text-tertiary"
                  aria-hidden="true"
                >
                  {String(i + 1).padStart(2, "0")}
                </span>
                <h3 className="mt-3 leading-snug font-semibold">{p.title}</h3>
                <p className="mt-2 text-[0.9375rem] leading-relaxed text-text-secondary">
                  {p.body}
                </p>
              </Card>
            </Reveal>
          ))}
        </div>

        <Reveal delay={0.2}>
          <div className="mt-10 flex flex-col items-center text-center">
            <ArrowDown className="size-5 text-text-tertiary" aria-hidden="true" />
            <p className="mt-4 max-w-2xl text-[1.125rem] leading-relaxed font-medium text-balance">
              {PROBLEM.resolution}
            </p>
          </div>
        </Reveal>
      </Container>
    </section>
  );
}
