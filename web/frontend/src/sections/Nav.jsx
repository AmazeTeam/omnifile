import { useEffect, useState } from "react";
import { Menu, X } from "lucide-react";

import { Container, DownloadButton } from "@/components/primitives";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { DOWNLOAD, NAV_LINKS } from "@/data/site";

export function Nav() {
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);

  // The bar is transparent over the hero and gains a surface once the page
  // moves, so the hero reads as full-bleed without the nav ever floating over
  // content it can't be read against.
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // A menu that stays open behind a scrolled page is a trap on mobile.
  useEffect(() => {
    document.body.style.overflow = open ? "hidden" : "";
    return () => {
      document.body.style.overflow = "";
    };
  }, [open]);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <header
      className={
        "fixed inset-x-0 top-0 z-50 transition-[background-color,border-color,box-shadow] " +
        "duration-[var(--duration-slow)] ease-[var(--ease-standard)] " +
        (scrolled || open
          ? "surface-frost border-b border-border shadow-[var(--shadow-xs)]"
          : "border-b border-transparent")
      }
    >
      <Container>
        <div className="flex h-16 items-center gap-6">
          <a href="#top" className="shrink-0" aria-label="OmniFile home">
            <Logo height={26} />
          </a>

          <nav className="hidden items-center gap-1 md:flex">
            {NAV_LINKS.map((l) => (
              <a
                key={l.href}
                href={l.href}
                className="rounded-[var(--radius-sm)] px-3 py-2 text-[0.875rem] text-text-secondary transition-colors duration-[var(--duration-base)] ease-[var(--ease-standard)] hover:bg-surface-sunken hover:text-foreground"
              >
                {l.label}
              </a>
            ))}
          </nav>

          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <div className="hidden lg:block">
              <DownloadButton download={DOWNLOAD} />
            </div>
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              aria-expanded={open}
              aria-label={open ? "Close menu" : "Open menu"}
              className="inline-flex size-9 items-center justify-center rounded-[var(--radius-md)] border border-border bg-surface text-text-secondary md:hidden"
            >
              {open ? <X className="size-4" /> : <Menu className="size-4" />}
            </button>
          </div>
        </div>
      </Container>

      {/* Mobile sheet: a real full-height panel with generous targets, not the
          desktop row stacked and shrunk. */}
      {open && (
        <div className="border-t border-border bg-background md:hidden">
          <Container className="py-4">
            <nav className="flex flex-col">
              {NAV_LINKS.map((l) => (
                <a
                  key={l.href}
                  href={l.href}
                  onClick={() => setOpen(false)}
                  className="border-b border-border-subtle py-3.5 text-[1.0625rem] text-foreground last:border-b-0"
                >
                  {l.label}
                </a>
              ))}
            </nav>
            <div className="pt-5">
              <DownloadButton download={DOWNLOAD} size="lg" />
            </div>
          </Container>
        </div>
      )}
    </header>
  );
}
