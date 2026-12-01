// Motion tokens (design-system/MASTER.md §7), the one place the panel's easing curves, durations and springs are set
// (design pass 2026-11-30, findings 17 and 43: they were typed by hand in 15+ places, several off MASTER; transitions
// that passed only a duration ran Motion's default easeInOut, and exits lasted as long as entries).
// CSS has the same values as custom properties (styles.css: --ease-*, --d-*). Calm: every helper gives duration 0.

/** MASTER §7 easing: standard for moves and morphs, enter for things arriving, exit for things leaving, emphasized for
 *  the few showpieces (draw-ins, number rolls). */
export const EASE = {
  standard: [0.2, 0, 0, 1],
  enter: [0, 0, 0.2, 1],
  exit: [0.4, 0, 1, 1],
  emphasized: [0.3, 0, 0, 1],
} as const;
export type EaseName = keyof typeof EASE;

/** MASTER §7 durations (seconds): instant (press), fast (hover, toggles, popovers), base (menus, tabs, panels), slow
 *  (dialogs, page entrance), number (number tickers). Scene lengths (600-1,800 ms, Home's intro) stay with the scene. */
export const DUR = { instant: 0.08, fast: 0.15, base: 0.22, slow: 0.32, number: 0.4 } as const;

/** Exits run at about 70 % of the entry (MASTER §7). */
export const EXIT_SHARE = 0.7;

/** MASTER §7 springs: `ui` for the nav pill, the dock and small sliding parts; `card` for the review result card's slight
 *  bounce (about 5 % overshoot). */
export const SPRING = {
  ui: { type: "spring", stiffness: 420, damping: 34 },
  card: { type: "spring", stiffness: 260, damping: 22 },
} as const;

/** The height fold (a tab switch, the page change's footer, a section opening): 250 ms on the enter curve (owner
 *  2026-11-16). */
export const FOLD_S = 0.25;
export const FOLD_EASE = EASE.enter;
/** Home's glide and the banners' (270 ms on the owner's gentle-start ease-out, owner 2026-11-15), kept in lib/glide.ts. */
export { GLIDE_S, GLIDE_EASE, glideEase } from "./glide";

/** A curve as CSS / Web Animations easing text. */
export const cssEase = (e: readonly number[]) => `cubic-bezier(${e.join(", ")})`;

const NONE = { duration: 0 } as const;
/** Something arriving: `d` seconds on the enter curve (Calm: at once). */
export const enter = (d: number, animated = true) => (animated ? { duration: d, ease: EASE.enter } : NONE);
/** Something leaving: 70 % of its entry `d`, on the exit curve (Calm: at once). */
export const exit = (d: number, animated = true) => (animated ? { duration: +(d * EXIT_SHARE).toFixed(3), ease: EASE.exit } : NONE);
/** Something moving or morphing in place: `d` seconds on the standard curve (Calm: at once). */
export const move = (d: number, animated = true) => (animated ? { duration: d, ease: EASE.standard } : NONE);
/** A MASTER spring, or at once in Calm. */
export const spring = (name: keyof typeof SPRING, animated = true) => (animated ? SPRING[name] : NONE);
