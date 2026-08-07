import { useEffect, useRef } from "react";

/**
 * Makes the ambient background (.bg-app-ambient, index.css) react to the
 * cursor: a soft glow follows the pointer and the dot-grid warps a few
 * pixels toward it. Drives raw CSS custom properties on the element via
 * `ref.current.style.setProperty`, never React state -- a mousemove-driven
 * re-render would touch the whole subtree under <main> on every pixel of
 * movement. This way only compositor-cheap background properties on one
 * element change; nothing else re-renders. "Only the background should
 * move" from the brief, taken literally.
 *
 * Values are lerped toward their target once per animation frame rather
 * than snapped to the raw pointer position -- the brief asks for "smooth,
 * subtle, premium," not a background that teleports to the cursor.
 *
 * `prefers-reduced-motion: reduce` skips the whole thing: no listeners
 * attached, no rAF loop started, so the background stays exactly as static
 * as it was before this hook existed.
 */
export function useInteractiveBackground<T extends HTMLElement>(): React.RefObject<T | null> {
  const ref = useRef<T>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduceMotion) return;

    // Current (animated) and target (raw pointer) state, in the same units
    // the CSS reads: x/y as 0-1 fractions of the element box, glow as 0-1.
    let curX = 0.5;
    let curY = 0.4;
    let curGlow = 0;
    let targetX = curX;
    let targetY = curY;
    let targetGlow = 0;

    let rafId = 0;
    let idleTimer = 0;

    const LERP = 0.12; // per-frame convergence -- low enough to feel like drift, not lag
    const WARP_PX = 7; // max dot-grid shift toward the cursor

    function lerp(a: number, b: number, t: number) {
      return a + (b - a) * t;
    }

    function tick() {
      curX = lerp(curX, targetX, LERP);
      curY = lerp(curY, targetY, LERP);
      curGlow = lerp(curGlow, targetGlow, LERP);

      const style = el!.style;
      style.setProperty("--cursor-x", `${(curX * 100).toFixed(2)}%`);
      style.setProperty("--cursor-y", `${(curY * 100).toFixed(2)}%`);
      style.setProperty("--cursor-glow", curGlow.toFixed(3));
      // Warp toward the cursor: offset from center, scaled down and capped.
      style.setProperty("--dot-shift-x", `${((curX - 0.5) * 2 * WARP_PX).toFixed(2)}px`);
      style.setProperty("--dot-shift-y", `${((curY - 0.5) * 2 * WARP_PX).toFixed(2)}px`);

      const settled =
        Math.abs(curX - targetX) < 0.0005 &&
        Math.abs(curY - targetY) < 0.0005 &&
        Math.abs(curGlow - targetGlow) < 0.0005;
      if (!settled) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    }

    function ensureLoop() {
      if (!rafId) rafId = requestAnimationFrame(tick);
    }

    function onPointerMove(e: PointerEvent) {
      const rect = el!.getBoundingClientRect();
      targetX = rect.width > 0 ? (e.clientX - rect.left) / rect.width : 0.5;
      targetY = rect.height > 0 ? (e.clientY - rect.top) / rect.height : 0.5;
      targetGlow = 1;
      window.clearTimeout(idleTimer);
      idleTimer = window.setTimeout(() => {
        targetGlow = 0;
        ensureLoop();
      }, 1500);
      ensureLoop();
    }

    function onPointerLeave() {
      targetGlow = 0;
      ensureLoop();
    }

    el.addEventListener("pointermove", onPointerMove);
    el.addEventListener("pointerleave", onPointerLeave);

    return () => {
      el.removeEventListener("pointermove", onPointerMove);
      el.removeEventListener("pointerleave", onPointerLeave);
      window.clearTimeout(idleTimer);
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, []);

  return ref;
}
