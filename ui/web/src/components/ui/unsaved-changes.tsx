// Unsaved changes bar: 21st.dev Unsaved changes id 9576 (stvenchg), code read 2026-11-15: no network calls; its
// shadcn Button and class-variance-authority replaced by our own classes (no new packages). CreamFlow changes
// (pages/accounts.md, settings.md; owner 2026-11-15):
// - its place follows the dock: just above the open dock and clear of the dock's hover labels, near the bottom edge
//   while the dock is minimized; it slides between the two (220 ms, ease-out), instantly in Calm;
// - the count of changed fields, the reason when saving is blocked, a note (changes apply between trades, §9b);
// - buttons: Reset (undo every change, stay), Discard (undo every change and leave the editor; shown when the page
//   gives `onDiscard`), and Save (or the page's own label, e.g. Add account). Where both show, they read and look
//   different (design pass 2026-11-30, finding 39): "Undo changes" is the outlined button, "Discard and close" a quiet
//   text button that says it leaves.
// - follow-up 2026-11-30 (owner): one bar for the whole app, drawn by UnsavedBarHost outside the pages; a page's
//   <UnsavedChanges> only hands it its state. Inside a page it rode the page's and the account editor's moving layers (a
//   fixed element inside a transformed one): it sat ~2,900 px down while the editor slid in, then appeared at once,
//   and went at once on close. Now it slides and fades in and out on its own (b724fe9's motion: 220-ms slide on the
//   ease-out curve, 180-ms fade and scale), also when the editor or the page it belongs to leaves; and its width
//   glides between its states (unsaved, field to fix, draft) with the height glide's 250-ms ease-out.
import { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { AnimatePresence, motion, useIsPresent } from "motion/react";
import { CircleCheck, CircleAlert, LoaderCircle, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/utils";
import { BAR_BOTTOM, useDockLayout } from "@/shell/Shell";
import { EASE, FOLD_EASE, FOLD_S, SPRING, T, cssEase, tw } from "@/lib/motion";

const SLIDE = { duration: T.barSlide, ease: EASE.enter };
const BAR_HEIGHT = 44;

export interface UnsavedChangesProps {
  open: boolean; count: number; saving?: boolean; error?: string | null; blocked?: string | null; onSave: () => void;
  /** undo every change and stay */
  onReset: () => void;
  /** undo every change and leave the editor (a new account: create nothing) */
  onDiscard?: () => void;
  saveLabel?: string; animated?: boolean; note?: string | null;
  /** shown instead of "0 unsaved changes" when the bar is open with nothing changed (a draft to save as checked) */
  idleLabel?: string;
  /** the Reset button's label where there is no separate Discard (Settings: "Discard") */
  resetLabel?: string;
  /** given: while saving is blocked, Save keeps its dimmed look but a click calls this (the account form shows what's
   *  missing and focuses the first field; owner 2026-12-01); without it, a blocked Save is disabled */
  onBlockedSave?: () => void;
}

/** True inside a page that is leaving (main.tsx sets it per page view): its bar leaves with it. */
export const PageLeavingContext = createContext(false);
export function PagePresence({ children }: { children: ReactNode }) {
  const present = useIsPresent();
  const outer = useContext(PageLeavingContext);
  return <PageLeavingContext.Provider value={outer || !present}>{children}</PageLeavingContext.Provider>;
}

// the one bar's state: the page that owns it now (the last one to open it), its props
type Entry = { id: string; props: UnsavedChangesProps };
let entry: Entry | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const snapshot = () => entry;

/** A page's unsaved-changes bar: hands its state to the app's one bar (UnsavedBarHost). Closed when the page or the
 *  editor it sits in leaves, or when it unmounts. */
export function UnsavedChanges(props: UnsavedChangesProps) {
  const id = useId();
  const present = useIsPresent();
  const leaving = useContext(PageLeavingContext);
  const open = props.open && present && !leaving;
  useLayoutEffect(() => {
    if (open) { entry = { id, props: { ...props, open: true } }; emit(); }
    else if (entry?.id === id && entry.props.open) { entry = { id, props: { ...entry.props, open: false } }; emit(); }
  });
  useEffect(() => () => { if (entry?.id === id) { entry = { id, props: { ...entry.props, open: false } }; emit(); } }, [id]);
  return null;
}

/** The app's one unsaved-changes bar (main.tsx, inside the app frame, before the dock: the dock's labels draw over it). */
export function UnsavedBarHost() {
  const e = useSyncExternalStore(subscribe, snapshot, snapshot);
  const { barBottom } = useDockLayout();
  const open = !!e?.props.open;
  // while the bar is open, toasts keep clear of it (--cf-bar-clear: the bar's top edge + air; toast.tsx)
  useEffect(() => {
    const root = document.documentElement.style;
    if (open) root.setProperty("--cf-bar-clear", `${barBottom + BAR_HEIGHT + 12}px`); else root.removeProperty("--cf-bar-clear");
    return () => { root.removeProperty("--cf-bar-clear"); };
  }, [open, barBottom]);
  return <AnimatePresence>{open && e && <Bar key="bar" {...e.props} barBottom={barBottom} />}</AnimatePresence>;
}

function Bar({ count, saving, error, blocked, onSave, onReset, onDiscard, saveLabel = "Save", animated = true, note, idleLabel, resetLabel, onBlockedSave, barBottom }: UnsavedChangesProps & { barBottom: number }) {
  const present = useIsPresent();
  const label = error ? error : saving ? "Saving…" : blocked ? blocked : count === 0 && idleLabel ? idleLabel : `${count} unsaved change${count === 1 ? "" : "s"}`;
  const Icon = error ? CircleAlert : saving ? LoaderCircle : blocked ? TriangleAlert : count ? TriangleAlert : CircleCheck;
  const lift = -(barBottom - BAR_BOTTOM.low);
  // the width glides between the bar's states: the pill is as wide as its content (+ its border), set before the first
  // paint, then every change glides (a page's state can settle a frame after the bar opens: it glides during the fade-in)
  const content = useRef<HTMLDivElement>(null);
  const pill = useRef<HTMLDivElement>(null);
  const target = useRef<number | null>(null);
  // measured right after every render and whenever the content resizes on its own (fonts); the glide is a Web
  // Animation like the contents' (below), so both start on the same frame and clock and the buttons stay inside
  const fitWidth = useRef(() => {});
  fitWidth.current = () => {
    const el = content.current, box = pill.current;
    if (!el || !box) return;
    // offsetWidth: the layout width, unscaled by the entrance's scale (whole pixels; the content ends in 6 px of padding)
    const next = el.offsetWidth + 2;
    if (next === target.current) return;
    const first = target.current === null;
    target.current = next;
    const from = parseFloat(getComputedStyle(box).width);   // where it shows now, a glide still running included
    box.getAnimations().forEach((a) => a.cancel());
    box.style.width = `${next}px`;
    if (first || !animated || !Number.isFinite(from)) return;
    box.animate([{ width: `${from}px` }, { width: `${next}px` }], { duration: FOLD_S * 1000, easing: cssEase(FOLD_EASE) });
  };
  useLayoutEffect(() => { fitWidth.current(); });
  useLayoutEffect(() => {
    const el = content.current;
    if (!el) return;
    const ro = new ResizeObserver(() => fitWidth.current());
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // after its entrance, the bar follows the dock (opened, minimized) on the dock's own spring (owner 2026-11-30)
  const [entered, setEntered] = useState(!animated);
  // a change of state (unsaved, field to fix, draft, saving): the icon (and its colour) and the label crossfade, and
  // the note and the buttons glide to their new places on the width's own curve (a FLIP on their layout positions,
  // which the entrance's scale doesn't touch), so nothing inside the bar snaps (owner 2026-11-30)
  const stateKey = `${error ? "e" : saving ? "s" : blocked ? "b" : count ? "c" : "i"}|${label}`;
  const noteRef = useRef<HTMLSpanElement>(null);
  const buttonsRef = useRef<HTMLSpanElement>(null);
  const lastX = useRef<(number | null)[]>([]);
  useLayoutEffect(() => {
    const els = [noteRef.current, buttonsRef.current];
    const xs = els.map((el) => (el ? el.offsetLeft : null));
    const prev = lastX.current;
    lastX.current = xs;
    if (!animated) return;
    els.forEach((el, i) => {
      const a = prev[i], b = xs[i];
      if (!el || a == null || b == null || Math.abs(a - b) < 0.5) return;
      // from where it shows now (a glide still running included) to its new place
      const t = getComputedStyle(el).transform;
      const now = t && t !== "none" ? new DOMMatrixReadOnly(t).m41 : 0;
      el.getAnimations().forEach((x) => x.cancel());
      el.animate([{ transform: `translateX(${a - b + now}px)` }, { transform: "translateX(0)" }], { duration: FOLD_S * 1000, easing: cssEase(FOLD_EASE) });
    });
  });
  // the buttons' enabled look (opacity) fades instead of switching (the app's button rule moves colours only)
  const btnFade = { transition: `opacity ${T.panel}s ${cssEase(EASE.enter)}, color ${T.barFade}s, background-color ${T.barFade}s, border-color ${T.barFade}s` };
  return (
    <motion.div role="status" aria-live="polite" data-unsaved data-bar-bottom={barBottom}
      initial={animated ? { opacity: 0, y: lift + 16, scale: 0.97 } : { opacity: 1, y: lift, scale: 1 }}
      animate={{ opacity: 1, y: lift, scale: 1 }}
      exit={animated ? { opacity: 0, y: lift + 16, scale: 0.97, transition: { y: SLIDE, opacity: { duration: T.barFade }, scale: { duration: T.barFade } } } : { opacity: 0, transition: { duration: 0 } }}
      transition={animated ? { y: entered ? SPRING.dock : SLIDE, opacity: { duration: T.barFade }, scale: { duration: T.barFade } } : { duration: 0 }}
      onAnimationComplete={() => { if (present) setEntered(true); }}
      className="fixed inset-x-0 z-[30] mx-auto flex w-fit max-w-[calc(100vw-32px)] justify-center"
      style={{ bottom: BAR_BOTTOM.low, pointerEvents: present ? undefined : "none" }}>
      <div ref={pill} className="flex justify-start overflow-hidden rounded-full border border-line-strong bg-bg-3 text-[13px] shadow-[0_12px_32px_rgba(0,0,0,.55)]">
        <div ref={content} className="flex w-max shrink-0 items-center gap-3 py-1.5 pl-4 pr-1.5">
          <span className="relative flex items-center">
            <AnimatePresence initial={false} mode="popLayout">
              <motion.span key={stateKey} className="flex items-center gap-3" data-bar-state={stateKey.split("|")[0]}
                initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={tw(T.panel, animated)}>
                <Icon className={cn("size-4 shrink-0", error || blocked ? "text-crit" : saving ? "animate-spin text-text-2" : count ? "text-warn" : "text-text-2")} aria-hidden="true" />
                <span className="whitespace-nowrap text-text-1">{label}</span>
              </motion.span>
            </AnimatePresence>
          </span>
          {/* the dot is its own element (owner 2026-11-18) in a group with its own gap, so the space is the same on both
              sides of it, about as wide as around the app's other separators */}
          {note && (
            <span ref={noteRef} className="-ml-1.5 hidden items-center gap-1.5 min-[1200px]:flex">
              <span className="text-text-3" aria-hidden="true" data-sep>·</span>
              <span className="whitespace-nowrap text-text-3">{note}</span>
            </span>
          )}
          <span ref={buttonsRef} className="ml-2 flex items-center gap-1.5">
            <button type="button" onClick={onReset} disabled={saving || count === 0} data-reset
              data-hint="Undo every unsaved change and stay here"
              style={btnFade} className="h-8 rounded-full border border-line-strong bg-bg-2 px-3.5 text-[13px] text-text-1 hover:border-text-3 disabled:cursor-not-allowed disabled:opacity-45">{resetLabel ?? (onDiscard ? "Undo changes" : "Reset")}</button>
            {onDiscard && (
              <button type="button" onClick={onDiscard} disabled={saving} data-discard
                data-hint="Undo every unsaved change and close the editor"
                className="h-8 rounded-full px-3 text-[13px] text-text-2 underline-offset-4 hover:text-text-1 hover:underline disabled:opacity-45">Discard and close</button>
            )}
            {/* blocked with onBlockedSave: the same dimmed look (aria-disabled, not disabled), but the click says why */}
            <button type="button" onClick={blocked && onBlockedSave ? onBlockedSave : onSave} disabled={saving || (!!blocked && !onBlockedSave)}
              aria-disabled={blocked && onBlockedSave ? true : undefined} data-save style={btnFade}
              className="h-8 rounded-full bg-cream px-4 text-[13px] font-semibold text-[#081a1b] hover:bg-[#fff0e0] disabled:cursor-not-allowed disabled:opacity-45 aria-disabled:opacity-45 aria-disabled:hover:bg-cream">{saveLabel}</button>
          </span>
        </div>
      </div>
    </motion.div>
  );
}
