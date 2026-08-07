// lucide v1 dropped brand marks, so there is no Github glyph to use here.
import { GitBranch } from "lucide-react";

import { Button, Container, DownloadButton, Reveal } from "@/components/primitives";
import { LogoMark } from "@/components/Logo";
import { DOWNLOAD, GITHUB_URL } from "@/data/site";

export function FinalCTA() {
  return (
    <section className="relative overflow-hidden border-t border-border-subtle py-24 sm:py-32">
      <div
        className="pointer-events-none absolute inset-0 -z-10"
        style={{ background: "var(--brand-wash)" }}
        aria-hidden="true"
      />
      <Container>
        <Reveal>
          <div className="mx-auto max-w-2xl text-center">
            <LogoMark size={44} className="mx-auto" />
            <h2 className="mt-7 text-[clamp(1.9rem,4.4vw,3rem)] leading-[1.1] font-semibold tracking-[-0.028em] text-balance">
              A smarter way to work with your files.
            </h2>
            <p className="mx-auto mt-5 max-w-xl text-[1.0625rem] leading-relaxed text-text-secondary text-pretty">
              OmniFile is in active development. The desktop build isn’t public yet — the source
              is, and it explains exactly how everything here works.
            </p>

            <div className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <DownloadButton download={DOWNLOAD} size="lg" />
              <Button
                as="a"
                href={GITHUB_URL}
                target="_blank"
                rel="noreferrer noopener"
                variant="secondary"
                size="lg"
              >
                <GitBranch className="size-4" />
                View the source
              </Button>
            </div>
          </div>
        </Reveal>
      </Container>
    </section>
  );
}
