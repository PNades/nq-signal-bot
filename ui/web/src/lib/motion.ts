// Motion values, the one place the panel's curves, durations and springs live. The values are the panel's motion as
// the owner approved it at b724fe9 (UI polish round 3), restored after the design pass (owner 2026-11-30: "restore the
// motion I approved before the design pass"; the design pass had moved them onto MASTER §7's grid and shortened exits).
// CSS keeps its own copies as custom properties (styles.css: --ease-*, --d-*). Calm: every use gives duration 0.

/** Curves (cubic-bezier control points). A timing without one uses Motion's own default curve, as at b724fe9. */
export const EASE = {
  /** MASTER's standard curve: the page rise, the stagger, the calendar's month swipe */
  standard: [0.2, 0, 0, 1],
  /** ease-out: the height fold, banners arriving, the account list's swap */
  enter: [0, 0, 0.2, 1],
  /** ease-in: things leaving (banners, the account list's swap, Home's cards) */
  exit: [0.4, 0, 1, 1],
  /** Home's line draw-in, the flip disks */
  emphasized: [0.3, 0, 0, 1],
  /** the number roll, the sparkline morph and draw-in, the Monte Carlo pieces */
  show: [0.22, 1, 0.36, 1],
  /** the delta ticker's chip flight */
  flight: [0.65, 0, 0.35, 1],
  /** hold-to-confirm letting go */
  release: [0.23, 1, 0.32, 1],
  /** the busy bar's sweep */
  sweep: [0.4, 0, 0.2, 1],
} as const;
export type Curve = (typeof EASE)[keyof typeof EASE];

/** Durations in seconds, by what moves (b724fe9). `In` = arriving, `Out` = leaving; one value where it was one. */
export const T = {
  /** page changes: the next page rises in, the leaving page fades out, the frame (Home <-> pages) crossfades */
  pageIn: 0.32, pageOut: 0.2, pageFade: 0.24, pageRisePx: 8,
  /** hover hints and info boxes */
  hintIn: 0.12, hintOut: 0.08,
  /** drop-down menus with a separate exit: option picker, month picker, account switcher */
  menuIn: 0.16, menuOut: 0.12,
  /** Performance's menus and date range (one value, in and out) */
  menu: 0.14,
  /** the notifications panel's exit */
  bellOut: 0.14,
  /** the dock's hover labels (in and out) */
  dockLabel: 0.14,
  /** the ? sheet's backdrop fade */
  sheetFade: 0.16,
  /** toasts */
  toastIn: 0.22, toastOut: 0.15,
  /** the unsaved-changes bar: its slide, and its fade and scale */
  barSlide: 0.22, barFade: 0.18,
  /** the account list <-> editor swap */
  swapIn: 0.22, swapOut: 0.15,
  /** panels that crossfade (Performance's tab content, the filter slot, Gameplan, Risk tabs, Review's answer panel) */
  panel: 0.2,
  /** Review's answer panel and result card leaving */
  cardOut: 0.12,
  /** the calendar's month swipe and day panel */
  calMonth: 0.24, dayPanel: 0.25,
  /** the palette's exit */
  paletteOut: 0.15,
  /** the splash fading out */
  splash: 0.22,
  /** Performance's entrance stagger: each item, and the step between items */
  item: 0.32, stagger: 0.05,
  /** number roll, sparkline morph and draw-in (KPI tiles); the stats grid's digit ticker (ms) */
  roll: 0.6, morph: 0.5, draw: 0.9, tickerMs: 420,
  /** the delta ticker's plain fades, its chip's flight, a leaving digit's fade */
  numFade: 0.16, numFlight: 0.42, numGhostOut: 0.4,
  /** Monte Carlo pieces: the ring and the position bar, and the split bar and meter */
  mcRing: 0.9, mcBar: 0.8,
  /** banners: arriving fade; leaving fade, then the fold after a delay */
  bannerFade: 0.22, bannerOutFade: 0.16, bannerOutFold: 0.26, bannerOutDelay: 0.14,
  /** the height fold (a tab switch, the page change's footer glide) */
  fold: 0.25,
} as const;

/** Springs (b724fe9). */
export const SPRING = {
  /** the nav pill and segment tabs */
  pill: { type: "spring", bounce: 0.05, duration: 0.25 },
  /** the dock's layout spring */
  dock: { type: "spring", stiffness: 420, damping: 36 },
  /** the notifications panel and its tab pill */
  bell: { type: "spring", stiffness: 420, damping: 34 },
  /** the command palette opening */
  palette: { type: "spring", stiffness: 420, damping: 36 },
  /** the palette's rows moving */
  paletteRow: { type: "spring", stiffness: 520, damping: 34, mass: 0.45 },
  /** the palette's highlight */
  paletteHighlight: { type: "spring", stiffness: 260, damping: 34, mass: 0.8 },
  /** the segmented control's pill */
  segmented: { type: "spring", stiffness: 500, damping: 38, mass: 0.8 },
  /** the slider's thumb */
  slider: { type: "spring", stiffness: 500, damping: 30, mass: 0.6 },
  /** the ? sheet's box */
  sheet: { type: "spring", stiffness: 360, damping: 30, mass: 0.7 },
  /** Review's result card */
  resultCard: { type: "spring", stiffness: 420, damping: 22, mass: 0.9 },
} as const;

/** The Home glide and the banners' (270 ms on the owner's gentle-start ease-out, owner 2026-11-15), in lib/glide.ts. */
export { GLIDE_S, GLIDE_EASE, glideEase } from "./glide";
export const FOLD_S = T.fold;
export const FOLD_EASE = EASE.enter;

/** A curve as CSS / Web Animations easing text. */
export const cssEase = (e: readonly number[]) => `cubic-bezier(${e.join(", ")})`;

const NONE = { duration: 0 } as const;
/** A tween of `d` seconds (Motion's default curve unless one is given); Calm: at once. */
export const tw = (d: number, animated = true, ease?: Curve | "easeOut") => (animated ? (ease ? { duration: d, ease } : { duration: d }) : NONE);
/** A spring by name; Calm: at once. */
export const spring = (name: keyof typeof SPRING, animated = true) => (animated ? SPRING[name] : NONE);
