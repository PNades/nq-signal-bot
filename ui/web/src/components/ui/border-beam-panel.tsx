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
// Batch 3 (the slow frames on entering Performance, owner 2026-11-30): the ring is no longer cut out by a CSS mask
// (a mask needs its own render surface, ≈ 145 ms of GPU raster on the first draw); an opaque cover the panel's colour
// sits inside the spinner instead, leaving the same 1.5-px band. And the gradient is painted at 512 px at most and
// scaled up (a conic gradient only changes with the angle, so the band looks the same): 7-8× less to raster; it is
// painted once on a 2D canvas, so the GPU sees a plain image (no gradient shader to set up on the first draw).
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
/** The painted gradient's side at most (px); the spinner is scaled up to the panel's diagonal. */
const SPIN_TEXTURE_PX = 512;

// the comets: [colour, alpha 0-1, angle in degrees]; the tip is the colour mixed 30 % (26 % for the second) with white
type Stop = [rgb: [number, number, number], alpha: number, deg: number];
function cometStops(c: [number, number, number], midAlpha: number, tipMix: number, start: number): Stop[] {
  const tip = c.map((v) => Math.round(v * tipMix + 255 * (1 - tipMix))) as [number, number, number];
  return [[c, 0, start], [c, 0.04, start + 18], [c, midAlpha, start + 46], [c, 1, start + 56], [tip, 1, start + 60], [c, 0, start + 63]];
}
/** A CSS colour (a token or any colour) as r, g, b, read from the browser. */
function rgbOf(css: string): [number, number, number] {
  const el = document.createElement("span");
  el.style.color = css;
  document.body.appendChild(el);
  const m = getComputedStyle(el).color.match(/[\d.]+/g)?.map(Number) ?? [255, 224, 194];
  el.remove();
  return [m[0], m[1], m[2]];
}
/** The comets painted once on a 2D canvas (as a plain image, the compositor only turns it): a CSS conic gradient made
 *  the GPU set up a gradient shader on Performance's first draw (≈ 120 ms; batch 3). Angles as in CSS: 0 at the top,
 *  clockwise. */
function paintComets(canvas: HTMLCanvasElement, px: number, beams: 1 | 2, colors: [string, string?] | undefined) {
  canvas.width = px; canvas.height = px;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const c0 = rgbOf(colors?.[0] ?? "var(--color-cream)");
  const stops = cometStops(c0, 0.55, 0.3, 0);
  if (beams === 2) stops.push(...cometStops(rgbOf(colors?.[1] ?? "#d0945a"), 0.5, 0.26, 198));
  const g = ctx.createConicGradient(-Math.PI / 2, px / 2, px / 2);
  g.addColorStop(0, "rgba(0,0,0,0)");
  for (const [[r, gg, b], a, deg] of stops) g.addColorStop(Math.min(1, deg / 360), `rgba(${r},${gg},${b},${a})`);
  g.addColorStop(1, "rgba(0,0,0,0)");
  ctx.clearRect(0, 0, px, px);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, px, px);
}

export function BorderBeamPanel({
  children, beams = 2, colors, thickness = 1.5, idleSpeed = 36, hoverSpeed = 200, glow = true, radius = 8, seed = 1,
  reducedMotion, className, style, ...props
}: BorderBeamPanelProps) {
  const rootRef = React.useRef<HTMLDivElement | null>(null);
  const ringSpin = React.useRef<HTMLCanvasElement | null>(null);
  const glowSpin = React.useRef<HTMLCanvasElement | null>(null);
  const systemReduced = useReducedMotion();
  const staticMode = reducedMotion === true || systemReduced;
  const onScreen = useVisibilityPause(rootRef);
  const animate = !staticMode && onScreen;
  const startAngle = React.useMemo(() => ((seed * 137.508) % 360 + 360) % 360, [seed]);
  const liveRef = React.useRef({ idleSpeed, hoverSpeed });
  liveRef.current = { idleSpeed, hoverSpeed };
  // the spinning square's side: the panel's diagonal, so the gradient covers every corner at any angle
  const [side, setSide] = React.useState(0);
  // the painted square's scale up to the diagonal (read by the turn's keyframes)
  const scaleRef = React.useRef(1);
  scaleRef.current = side > SPIN_TEXTURE_PX ? side / SPIN_TEXTURE_PX : 1;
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
    const els = [ringSpin.current, glowSpin.current].filter((e): e is HTMLCanvasElement => e !== null);
    if (staticMode) {
      for (const e of els) e.style.transform = `translate(-50%, -50%) rotate(${PARKED_ANGLE}deg) scale(${scaleRef.current})`;
      return;
    }
    if (!animate) return;
    const turnMs = (360 / liveRef.current.idleSpeed) * 1000;
    const anims = els.map((e) => {
      e.style.transform = "";
      const k = scaleRef.current;
      const a = e.animate([{ transform: `translate(-50%, -50%) rotate(0deg) scale(${k})` }, { transform: `translate(-50%, -50%) rotate(360deg) scale(${k})` }],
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
  }, [animate, staticMode, side]);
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
  const tex = Math.max(1, Math.min(SPIN_TEXTURE_PX, side));
  React.useLayoutEffect(() => {
    for (const c of [ringSpin.current, glowSpin.current]) if (c) paintComets(c, tex, beams, colors);
  }, [tex, beams, colors]);
  const spin: React.CSSProperties = { width: tex, height: tex };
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
      {glow ? <div aria-hidden="true" className="mk-beam-glow"><canvas ref={glowSpin} className="mk-beam-spin" style={spin} /></div> : null}
      <div aria-hidden="true" className="mk-beam-ring"><canvas ref={ringSpin} className="mk-beam-spin" style={spin} /><div className="mk-beam-cover" /></div>
      {children}
    </div>
  );
}

export default BorderBeamPanel;
