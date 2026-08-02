import type { ReactNode } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/**
 * Shared building blocks for the Benchmark dashboard. Kept local to the feature:
 * these are layout/idiom helpers over the design system, not new design-system
 * components (which would belong in components/ui).
 */

/** A titled section — the page's primary structural unit. */
export function Section({
  title,
  step,
  description,
  actions,
  children,
  className,
}: {
  title: string;
  step?: number;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("rounded-lg border border-border/60 bg-card/40", className)}>
      <header className="flex items-center justify-between gap-3 border-b border-border/60 px-4 py-2.5">
        <div className="flex items-center gap-2.5">
          {step !== undefined && (
            <span
              aria-hidden="true"
              className="flex size-5 shrink-0 items-center justify-center rounded-full bg-muted text-[0.65rem] font-semibold text-muted-foreground"
            >
              {step}
            </span>
          )}
          <div>
            <h2 className="text-sm font-semibold text-foreground">{title}</h2>
            {description && (
              <p className="text-xs text-muted-foreground">{description}</p>
            )}
          </div>
        </div>
        {actions}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

/** A compact labelled metric, for the progress and results readouts. */
export function Stat({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: string;
  tone?: "default" | "accent";
}) {
  return (
    <div className="rounded-md border border-border/50 bg-background/60 px-3 py-2">
      <div className="text-[0.65rem] font-medium tracking-wide text-muted-foreground uppercase">
        {label}
      </div>
      <div
        className={cn(
          "mt-0.5 font-mono text-sm tabular-nums",
          tone === "accent" ? "font-semibold text-primary" : "text-foreground"
        )}
      >
        {value}
      </div>
    </div>
  );
}

/** Labelled number input used across the configuration grid. */
export function NumberField({
  label,
  value,
  onChange,
  min = 0,
  max,
  hint,
  disabled,
  id,
}: {
  label: string;
  value: number;
  onChange: (n: number) => void;
  min?: number;
  max?: number;
  hint?: string;
  disabled?: boolean;
  id: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <Label htmlFor={id} className="text-xs font-medium text-foreground">
        {label}
      </Label>
      <Input
        id={id}
        type="number"
        min={min}
        max={max}
        value={value}
        disabled={disabled}
        onChange={(e) => {
          const next = Number(e.target.value);
          if (Number.isNaN(next)) return;
          onChange(Math.max(min, max !== undefined ? Math.min(max, next) : next));
        }}
        className="h-8"
      />
      {/* Helper text sits under the field it describes (not in a tooltip) so the
          constraint is readable without interaction. */}
      {hint && <span className="text-[0.68rem] leading-tight text-muted-foreground">{hint}</span>}
    </div>
  );
}

/** An inline on/off control for a boolean option. */
export function Toggle({
  label,
  description,
  enabled,
  onToggle,
  disabled,
}: {
  label: string;
  description: string;
  enabled: boolean;
  onToggle: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      aria-label={label}
      disabled={disabled}
      onClick={onToggle}
      className={cn(
        "flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left transition-colors duration-fast",
        "focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
        "disabled:pointer-events-none disabled:opacity-50",
        enabled ? "border-primary/40 bg-primary/5" : "border-border/60 hover:bg-muted/50"
      )}
    >
      <span className="min-w-0">
        <span className="block text-xs font-medium text-foreground">{label}</span>
        <span className="block truncate text-[0.68rem] text-muted-foreground">{description}</span>
      </span>
      <span
        aria-hidden="true"
        className={cn(
          "relative h-4 w-7 shrink-0 rounded-full transition-colors duration-fast",
          enabled ? "bg-primary" : "bg-muted-foreground/30"
        )}
      >
        <span
          className={cn(
            "absolute top-0.5 size-3 rounded-full bg-background transition-all duration-fast",
            enabled ? "left-3.5" : "left-0.5"
          )}
        />
      </span>
    </button>
  );
}

