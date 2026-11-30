// A page change's motion with a clean first frame (design pass 2026-11-30, finding 3, owner: "page changes start from a
// clean first frame, no jump into the rise or fade").
//
// Before, the entrance's clock started when the next page mounted, and a heavy page (Performance, Review, Home) takes
// 60-140 ms to render and lay out: its first visible frame was already 2-3.7 px into the 8-px rise with its opacity at
// 0.4-0.6, and the page that was leaving dropped from 1 to 0.34 in that same frame. Here both clocks start only after the
// next page's first frame is on screen: the entering page paints that frame at its starting point (opacity, 8 px down),
// the leaving page paints it unchanged, and from the frame after, both run their full time (MASTER §8: the leaving page
// fades out 200 ms where it is, the next rises in 320 ms). The motion is driven frame by frame and one frame counts at
// most 34 ms of it (the page-change glide's rule), so the heavy frames a page still paints after its first (charts and
// canvases: 60-200 ms) slow it a little instead of skipping most of it. Data-ready-before-reveal is untouched (the page
// is already filled when it mounts). Calm: no motion at all (the swap is instant, as before).
//
// Used as AnimatePresence's direct child: it reports its exit through usePresence, and lifts the leaving page out of
// the flow itself (what popLayout does for motion components, which doesn't reach this one).
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref } from "react";
import { usePresence } from "motion/react";

type Ease = readonly [number, number, number, number] | "easeOut";
export interface PageMotionProps {
  animated: boolean;
  /** where the entrance starts (opacity and the rise's offset); omitted = no entrance */
  from?: { opacity?: number; y?: number };
  inS: number; inEase: Ease; outS: number; outEase: Ease;
  className?: string; children: ReactNode; ref?: Ref<HTMLDivElement>;
  [data: `data-${string}`]: string | undefined;
}

/** Runs `fn` once the frame being prepared now has been painted (the second animation frame from here). */
function afterNextPaint(fn: () => void) {
  let r2 = 0;
  const r1 = requestAnimationFrame(() => { r2 = requestAnimationFrame(fn); });
  return () => { cancelAnimationFrame(r1); cancelAnimationFrame(r2); };
}
/** One frame counts at most this much animation time (the page-change glide's rule, shell/page.tsx GLIDE_STEP_MS): a
 *  late frame (a heavy page still painting: 60-200 ms in the measurements) slows the motion instead of jumping it. */
const STEP_MS = 34;
type Curve = (p: number) => number;
function bezier(x1: number, y1: number, x2: number, y2: number): Curve {
  const x = (t: number) => 3 * (1 - t) * (1 - t) * t * x1 + 3 * (1 - t) * t * t * x2 + t * t * t;
  const y = (t: number) => 3 * (1 - t) * (1 - t) * t * y1 + 3 * (1 - t) * t * t * y2 + t * t * t;
  return (p) => { if (p <= 0) return 0; if (p >= 1) return 1; let lo = 0, hi = 1; for (let i = 0; i < 24; i++) { const m = (lo + hi) / 2; if (x(m) < p) lo = m; else hi = m; } return y((lo + hi) / 2); };
}
const curveOf = (e: Ease): Curve => (e === "easeOut" ? bezier(0, 0, 0.58, 1) : bezier(e[0], e[1], e[2], e[3]));
/** A frame-driven tween: `frame(progress)` each frame, time advancing at most STEP_MS a frame; returns a stop. */
function tween(ms: number, curve: Curve, frame: (p: number) => void, done: () => void) {
  let t = 0, prev = 0, raf = 0;
  const tick = (now: number) => {
    t += prev ? Math.min(Math.max(0, now - prev), STEP_MS) : 0;
    prev = now;
    const p = Math.min(1, t / ms);
    frame(curve(p));
    if (p < 1) raf = requestAnimationFrame(tick); else done();
  };
  raf = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(raf);
}

export function PageMotion({ animated, from, inS, inEase, outS, outEase, className, children, ref, ...data }: PageMotionProps) {
  const node = useRef<HTMLDivElement | null>(null);
  const [isPresent, safeToRemove] = usePresence();
  // the starting point, in the very first render (so the first frame shows it); never changed by React afterwards
  const [start] = useState<CSSProperties | undefined>(() => (animated && from
    ? { opacity: from.opacity ?? 1, transform: from.y ? `translateY(${from.y}px)` : undefined, willChange: "opacity, transform" } : undefined));
  const setRef = (el: HTMLDivElement | null) => {
    node.current = el;
    if (typeof ref === "function") ref(el); else if (ref) (ref as { current: HTMLDivElement | null }).current = el;
  };
  // the entrance: frame by frame from the starting point the first frame showed, the inline style cleared at the end
  // (nothing left on the element: a transform would capture the page's fixed bars)
  const stopIn = useRef<(() => void) | null>(null);
  useEffect(() => {
    const el = node.current;
    if (!el || !start) return;
    const o0 = Number(start.opacity ?? 1), y0 = from?.y ?? 0;
    let stop: (() => void) | null = null;
    const cancel = afterNextPaint(() => {
      stop = tween(inS * 1000, curveOf(inEase), (k) => {
        el.style.opacity = String(o0 + (1 - o0) * k);
        el.style.transform = y0 ? `translateY(${(y0 * (1 - k)).toFixed(3)}px)` : "";
      }, () => { el.style.opacity = ""; el.style.transform = ""; el.style.willChange = ""; stopIn.current = null; });
      stopIn.current = stop;
    });
    return () => { cancel(); stop?.(); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // the leaving page is taken out of the flow in the commit that brings the next page, before anything is painted (at
  // its own place and size), so the next page starts at the top; this is what AnimatePresence's popLayout did for the
  // motion components (it doesn't reach this one)
  useLayoutEffect(() => {
    const el = node.current;
    if (isPresent || !el) return;
    const top = el.offsetTop, left = el.offsetLeft, width = el.offsetWidth, height = el.offsetHeight;
    Object.assign(el.style, { position: "absolute", top: `${top}px`, left: `${left}px`, width: `${width}px`, height: `${height}px`, pointerEvents: "none" });
  }, [isPresent]);
  // the exit: the fade starts once the next page's first frame is on screen too, frame by frame; the page is removed
  // when it ends
  useEffect(() => {
    if (isPresent) return;
    const el = node.current;
    if (!animated || !el) { safeToRemove?.(); return; }
    let stop: (() => void) | null = null;
    const cancel = afterNextPaint(() => {
      stopIn.current?.();
      const o = Number(getComputedStyle(el).opacity);
      el.style.transform = "";
      // its own compositor layer while it fades (the opacity changes then never repaint the page)
      el.style.willChange = "opacity";
      stop = tween(outS * 1000, curveOf(outEase), (k) => { el.style.opacity = String(o * (1 - k)); }, () => safeToRemove?.());
    });
    return () => { cancel(); stop?.(); };
  }, [isPresent]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div ref={setRef} className={className} style={start} {...data}>{children}</div>;
}
