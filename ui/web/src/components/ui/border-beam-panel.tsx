"use client";
// Border Beam Panel: 21st.dev id 23408 (rmahammad, from Motiq, MIT), code read 2026-11-15: no network calls.
// CreamFlow changes: the comets in cream and caramel-gold, the panel on the card surface, the Motiq token sheet
// dropped. The panel's CSP blocks inline <style> elements, so the ring and glow CSS lives in styles.css (`.mk-beam`),
// fed by CSS variables set on the element (radius, ring thickness, the conic gradient; build stage 3).
// Design pass 2026-11-30 (finding 20): the turn is a compositor animation. The gradient is painted once on a square
// (the panel's diagonal) inside the ring, and that square rotates by a CSS transform animation (Web Animations API),
// which the browser runs on its compositor: no script, style or paint work per frame. Before, a script wrote the angle
// into a CSS variable on the panel 60 times a second, restyling the panel and everything in it (≈ 230 ms of style work
// per second, ≈ 300 ms of main-thread work in all, on the Trades table). The hover speed-up keeps its spring: a short
// script loop runs only while the speed changes, setting the animation's playback rate. Same look, same speeds.
import * as React from "react";
import { cn } from "@/lib/utils";

function useReducedMotion(): boolean {
  const [reduced, setReduced] = React.useState(() => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  React.useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setReduced(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

function useVisibilityPause<T extends Element>(ref: React.RefObject<T | null>): boolean {
  const [onScreen, setOnScreen] = React.useState(true);
  const [tabVisible, setTabVisible] = React.useState(true);
  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver((entries) => setOnScreen(entries.some((e) => e.isIntersecting)), { threshold: 0.05 });
    io.observe(el);
    return () => io.disconnect();
  }, [ref]);
  React.useEffect(() => {
    const onVis = () => setTabVisible(document.visibilityState !== "hidden");
    onVis();
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);
  return onScreen && tabVisible;
}

export interface BorderBeamPanelProps extends React.HTMLAttributes<HTMLDivElement> {
  beams?: 1 | 2; colors?: [string, string?]; thickness?: number; idleSpeed?: number; hoverSpeed?: number;
  glow?: boolean; radius?: number; seed?: number; reducedMotion?: boolean;
}

class Spring {
  x: number; v = 0; target: number; k: number; d: number;
  constructor(value: number, k: number, d: number) { this.x = value; this.target = value; this.k = k; this.d = d; }
  step(dt: number) { const a = this.k * (this.target - this.x) - this.d * this.v; this.v += a * dt; this.x += this.v * dt; return this.x; }
}
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));
const PARKED_ANGLE = 40;

function comet(tail: string, head: string, tip: string, midAlpha: number, start: number) {
  return [
    `color-mix(in srgb, ${tail} 4%, transparent) ${start + 18}deg`,
    `color-mix(in srgb, ${tail} ${midAlpha}%, transparent) ${start + 46}deg`,
    `${head} ${start + 56}deg`, `${tip} ${start + 60}deg`, `transparent ${start + 63}deg`,
  ].join(", ");
}
function ringGradient(beams: 1 | 2, colors: [string, string?] | undefined) {
  const c0 = colors?.[0] ?? "var(--color-cream)";
  const stops = ["transparent 0deg", comet(c0, c0, `color-mix(in srgb, ${c0} 30%, #ffffff)`, 55, 0)];
  if (beams === 2) {
    const c1 = colors?.[1] ?? "#d0945a";
    stops.push("transparent 198deg", comet(c1, c1, `color-mix(in srgb, ${c1} 26%, #ffffff)`, 50, 198));
  }
  stops.push("transparent 360deg");
  return `conic-gradient(from 0deg, ${stops.join(", ")})`;
}

export function BorderBeamPanel({
  children, beams = 2, colors, thickness = 1.5, idleSpeed = 36, hoverSpeed = 200, glow = true, radius = 8, seed = 1,
  reducedMotion, className, style, ...props
}: BorderBeamPanelProps) {
  const rootRef = React.useRef<HTMLDivElement | null>(null);
  const ringSpin = React.useRef<HTMLDivElement | null>(null);
  const glowSpin = React.useRef<HTMLDivElement | null>(null);
  const systemReduced = useReducedMotion();
  const staticMode = reducedMotion === true || systemReduced;
  const onScreen = useVisibilityPause(rootRef);
  const animate = !staticMode && onScreen;
  const startAngle = React.useMemo(() => ((seed * 137.508) % 360 + 360) % 360, [seed]);
  const liveRef = React.useRef({ idleSpeed, hoverSpeed });
  liveRef.current = { idleSpeed, hoverSpeed };
  // the spinning square's side: the panel's diagonal, so the gradient covers every corner at any angle
  const [side, setSide] = React.useState(0);
  React.useLayoutEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const size = () => setSide(Math.ceil(Math.hypot(el.offsetWidth, el.offsetHeight)) + 4);
    size();
    const ro = new ResizeObserver(size);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // the turn: one compositor animation per spinner (no per-frame script or style work); the angle carries over when
  // it is paused (off screen, hidden tab) and resumed
  const angleRef = React.useRef(startAngle);
  const animsRef = React.useRef<Animation[]>([]);
  const speedRef = React.useRef(new Spring(idleSpeed, 30, 11));
  React.useEffect(() => {
    const els = [ringSpin.current, glowSpin.current].filter((e): e is HTMLDivElement => e !== null);
    if (staticMode) {
      for (const e of els) e.style.transform = `translate(-50%, -50%) rotate(${PARKED_ANGLE}deg)`;
      return;
    }
    if (!animate) return;
    const turnMs = (360 / liveRef.current.idleSpeed) * 1000;
    const anims = els.map((e) => {
      e.style.transform = "";
      const a = e.animate([{ transform: "translate(-50%, -50%) rotate(0deg)" }, { transform: "translate(-50%, -50%) rotate(360deg)" }],
        { duration: turnMs, iterations: Infinity, easing: "linear" });
      a.currentTime = ((((angleRef.current % 360) + 360) % 360) / 360) * turnMs;
      a.playbackRate = speedRef.current.x / liveRef.current.idleSpeed;
      return a;
    });
    animsRef.current = anims;
    return () => {
      const t = anims[0]?.currentTime;
      if (typeof t === "number") angleRef.current = (t / turnMs) * 360;
      for (const a of anims) a.cancel();
      animsRef.current = [];
    };
  }, [animate, staticMode]);
  // hover speeds it up (and leaving slows it down) on the same spring as before: a short script loop runs only while
  // the speed is changing, setting the animations' playback rate
  const rampRef = React.useRef(0);
  const ramp = React.useCallback((target: number) => {
    speedRef.current.target = target;
    if (rampRef.current) return;
    let last = 0;
    const frame = (now: number) => {
      const dt = last ? clamp((now - last) / 1000, 0, 0.05) : 1 / 60;
      last = now;
      const sp = speedRef.current, x = sp.step(dt);
      for (const a of animsRef.current) a.playbackRate = x / liveRef.current.idleSpeed;
      if (Math.abs(sp.target - x) < 0.5 && Math.abs(sp.v) < 0.5) {
        sp.x = sp.target; sp.v = 0;
        for (const a of animsRef.current) a.playbackRate = sp.x / liveRef.current.idleSpeed;
        rampRef.current = 0;
        return;
      }
      rampRef.current = requestAnimationFrame(frame);
    };
    rampRef.current = requestAnimationFrame(frame);
  }, []);
  React.useEffect(() => () => cancelAnimationFrame(rampRef.current), []);
  const gradient = React.useMemo(() => ringGradient(beams, colors), [beams, colors]);
  const spin: React.CSSProperties = { width: side, height: side, background: gradient };
  return (
    <div
      ref={rootRef}
      onPointerEnter={() => ramp(liveRef.current.hoverSpeed)}
      onPointerLeave={() => ramp(liveRef.current.idleSpeed)}
      className={cn("mk-beam relative w-full border border-line-strong/70 bg-bg-2", className)}
      style={{ borderRadius: `${radius}px`, isolation: "isolate",
        ["--mk-beam-radius" as string]: `${radius}px`, ["--mk-beam-pad" as string]: `${Math.max(1, thickness)}px`, ...style }}
      {...props}
    >
      {glow ? <div aria-hidden="true" className="mk-beam-glow"><div ref={glowSpin} className="mk-beam-spin" style={spin} /></div> : null}
      <div aria-hidden="true" className="mk-beam-ring"><div ref={ringSpin} className="mk-beam-spin" style={spin} /></div>
      {children}
    </div>
  );
}

export default BorderBeamPanel;
