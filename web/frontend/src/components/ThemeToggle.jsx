import { useCallback, useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

const KEY = "omnifile-theme";

/**
 * Light/dark, mirroring the desktop app.
 *
 * The app runs next-themes with `defaultTheme="system"`, so the site follows
 * the system setting until the visitor overrides it — same behaviour, without
 * pulling in a library for one toggle. The initial class is applied by the
 * inline script in index.html; this only handles changes after hydration,
 * which is why there is no flash.
 */
export function ThemeToggle({ className = "" }) {
  const [dark, setDark] = useState(
    () => typeof document !== "undefined" && document.documentElement.classList.contains("dark")
  );

  // Keep following the system while the visitor has not chosen explicitly.
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = (e) => {
      if (localStorage.getItem(KEY)) return;
      document.documentElement.classList.toggle("dark", e.matches);
      setDark(e.matches);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const toggle = useCallback(() => {
    setDark((wasDark) => {
      const next = !wasDark;
      document.documentElement.classList.toggle("dark", next);
      try {
        localStorage.setItem(KEY, next ? "dark" : "light");
      } catch {
        /* private mode — the toggle still works for this session */
      }
      return next;
    });
  }, []);

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      className={
        "inline-flex size-9 items-center justify-center rounded-[var(--radius-md)] " +
        "border border-border bg-surface text-text-secondary " +
        "transition-colors duration-[var(--duration-base)] ease-[var(--ease-standard)] " +
        `hover:text-foreground hover:bg-surface-sunken ${className}`
      }
    >
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}
