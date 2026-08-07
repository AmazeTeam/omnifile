/**
 * Desktop-window chrome around a product visual.
 *
 * Its only job is to say "this is a desktop application, not a web tab" — so
 * it stays a plain title bar with a title, no fake traffic-light macOS dots on
 * a Windows-first product and no ornament beyond a hairline and a shadow.
 */
export function WindowFrame({ title = "OmniFile", className = "", children }) {
  return (
    <div
      className={
        "overflow-hidden rounded-[var(--radius-xl)] border border-border bg-surface " +
        `shadow-[var(--shadow-xl)] ${className}`
      }
    >
      <div className="flex items-center gap-2 border-b border-border bg-surface-sunken px-3.5 py-2.5">
        <span className="flex gap-1.5" aria-hidden="true">
          <span className="size-2.5 rounded-full bg-[var(--color-neutral-300)] dark:bg-[var(--color-neutral-700)]" />
          <span className="size-2.5 rounded-full bg-[var(--color-neutral-300)] dark:bg-[var(--color-neutral-700)]" />
          <span className="size-2.5 rounded-full bg-[var(--color-neutral-300)] dark:bg-[var(--color-neutral-700)]" />
        </span>
        <span className="mx-auto pr-8 text-[0.72rem] font-medium text-text-tertiary">{title}</span>
      </div>
      {children}
    </div>
  );
}
