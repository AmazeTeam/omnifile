import { Container } from "@/components/primitives";
import { Logo } from "@/components/Logo";
import { FOOTER_LINKS } from "@/data/site";

export function Footer() {
  return (
    <footer className="border-t border-border bg-surface-sunken py-14">
      <Container>
        <div className="grid gap-10 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.6fr)_repeat(2,minmax(0,1fr))] lg:gap-16">
          <div>
            <Logo height={24} />
            <p className="mt-4 max-w-sm text-[0.9375rem] leading-relaxed text-text-secondary">
              A local-first desktop application that indexes your documents and answers questions
              about them, with a citation for every claim.
            </p>
          </div>

          {FOOTER_LINKS.map((col) => (
            <div key={col.title}>
              <h3 className="font-mono text-[0.7rem] tracking-[0.14em] text-text-tertiary uppercase">
                {col.title}
              </h3>
              <ul className="mt-4 space-y-2.5">
                {col.links.map((l) => (
                  <li key={l.label}>
                    <a
                      href={l.href}
                      {...(l.external ? { target: "_blank", rel: "noreferrer noopener" } : {})}
                      className="text-[0.9375rem] text-text-secondary transition-colors duration-[var(--duration-base)] ease-[var(--ease-standard)] hover:text-foreground"
                    >
                      {l.label}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        <div className="mt-12 flex flex-col gap-3 border-t border-border pt-6 text-[0.8125rem] text-text-tertiary sm:flex-row sm:items-center">
          <p>© {new Date().getFullYear()} OmniFile</p>
          <p className="sm:ml-auto">Desktop build in development</p>
        </div>
      </Container>
    </footer>
  );
}
