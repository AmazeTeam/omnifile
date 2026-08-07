import wordmark from "@/assets/branding/omnifile-logo-horizontal.png";
import icon from "@/assets/branding/omnifile-icon.png";

/**
 * The real mark, shipped with the desktop app — not a re-drawing.
 *
 * The source PNGs are transparent artwork on a light-ish sweep, which stays
 * legible on both themes, so no per-theme variant is needed.
 */
export function Logo({ className = "", height = 28 }) {
  return (
    <img
      src={wordmark}
      alt="OmniFile"
      height={height}
      style={{ height }}
      className={`w-auto select-none ${className}`}
      draggable="false"
    />
  );
}

export function LogoMark({ size = 32, className = "" }) {
  return (
    <img
      src={icon}
      alt=""
      aria-hidden="true"
      width={size}
      height={size}
      style={{ width: size, height: size }}
      className={`select-none ${className}`}
      draggable="false"
    />
  );
}
