import { motion, useReducedMotion } from "framer-motion";

/**
 * The small shared vocabulary every section is built from.
 *
 * Kept in one file because these are one-screen pieces with no internal state;
 * splitting them across six files would add navigation cost without adding
 * clarity. Anything that grows logic moves out to its own file.
 */

export function Container({ className = "", children }) {
  return (
    <div className={`mx-auto w-full max-w-[1200px] px-5 sm:px-8 ${className}`}>{children}</div>
  );
}

/**
 * Scroll reveal. Deliberately small: 16px and a fade, once, never on
 * horizontal axis — a page where every block slides in from the side reads as
 * a template. Honours prefers-reduced-motion by rendering statically.
 */
export function Reveal({ children, delay = 0, y = 16, className = "" }) {
  const reduced = useReducedMotion();
  if (reduced) return <div className={className}>{children}</div>;

  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-80px" }}
      transition={{ duration: 0.5, delay, ease: [0.2, 0, 0, 1] }}
    >
      {children}
    </motion.div>
  );
}

export function Eyebrow({ children }) {
  return (
    <div className="inline-flex items-center gap-2 text-[0.7rem] font-semibold tracking-[0.14em] text-text-tertiary uppercase">
      <span className="h-px w-6 bg-[var(--color-cyan-500)]" aria-hidden="true" />
      {children}
    </div>
  );
}

export function SectionHeading({ eyebrow, title, lead, align = "left", className = "" }) {
  const centred = align === "center";
  return (
    <div className={`${centred ? "mx-auto max-w-2xl text-center" : "max-w-2xl"} ${className}`}>
      {eyebrow && (
        <div className={centred ? "flex justify-center" : ""}>
          <Eyebrow>{eyebrow}</Eyebrow>
        </div>
      )}
      <h2 className="mt-4 text-[clamp(1.75rem,3.6vw,2.6rem)] leading-[1.12] font-semibold tracking-[-0.022em] text-balance">
        {title}
      </h2>
      {lead && (
        <p className="mt-4 text-[1.0625rem] leading-relaxed text-text-secondary text-pretty">
          {lead}
        </p>
      )}
    </div>
  );
}

const buttonBase =
  "inline-flex items-center justify-center gap-2 rounded-[var(--radius-md)] font-medium " +
  "transition-[background-color,border-color,color,box-shadow,transform] duration-[var(--duration-base)] " +
  "ease-[var(--ease-standard)] active:translate-y-px disabled:pointer-events-none";

const buttonSizes = {
  md: "h-10 px-4 text-[0.9375rem]",
  lg: "h-12 px-6 text-[1rem]",
};

export function Button({
  as = "button",
  variant = "primary",
  size = "md",
  className = "",
  children,
  ...rest
}) {
  const Tag = as;
  const variants = {
    primary:
      "bg-primary text-primary-foreground shadow-[var(--shadow-sm)] " +
      "hover:brightness-110 hover:shadow-[var(--shadow-md)]",
    secondary:
      "border border-border bg-surface text-foreground hover:bg-surface-sunken " +
      "hover:border-[color-mix(in_oklch,var(--border)_60%,var(--primary))]",
    ghost: "text-text-secondary hover:text-foreground hover:bg-surface-sunken",
  };
  return (
    <Tag className={`${buttonBase} ${buttonSizes[size]} ${variants[variant]} ${className}`} {...rest}>
      {children}
    </Tag>
  );
}

/**
 * The download control.
 *
 * There is no public build yet, so this must not look like a working download.
 * It renders as a disabled control carrying its own status, and flips to a real
 * link the moment DOWNLOAD.available becomes true — no other file changes.
 */
export function DownloadButton({ download, size = "md", className = "" }) {
  if (download.available && download.url) {
    return (
      <Button as="a" href={download.url} size={size} className={className}>
        {download.label}
      </Button>
    );
  }
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      <Button
        as="button"
        type="button"
        size={size}
        disabled
        aria-disabled="true"
        title="No public build yet"
        className="cursor-not-allowed opacity-70 shadow-none hover:brightness-100 hover:shadow-none"
      >
        {download.label}
      </Button>
      <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-1 text-[0.72rem] font-medium text-text-secondary">
        <span
          className="size-1.5 rounded-full bg-[var(--color-warning-500)]"
          aria-hidden="true"
        />
        {download.state}
      </span>
    </span>
  );
}

export function Card({ className = "", children, ...rest }) {
  return (
    <div
      className={
        "rounded-[var(--radius-lg)] border border-border bg-surface " +
        "transition-[border-color,box-shadow,transform] duration-[var(--duration-base)] " +
        `ease-[var(--ease-standard)] ${className}`
      }
      {...rest}
    >
      {children}
    </div>
  );
}
