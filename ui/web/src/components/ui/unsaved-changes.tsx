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
import { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useSyncExternalStore, type ReactNode } from "react";
import { AnimatePresence, animate as animateValue, motion, useIsPresent, useMotionValue } from "motion/react";
import { CircleCheck, CircleAlert, LoaderCircle, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/utils";
import { BAR_BOTTOM, useDockLayout } from "@/shell/Shell";
import { EASE, FOLD_EASE, FOLD_S, T } from "@/lib/motion";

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

function Bar({ count, saving, error, blocked, onSave, onReset, onDiscard, saveLabel = "Save", animated = true, note, idleLabel, resetLabel, barBottom }: UnsavedChangesProps & { barBottom: number }) {
  const present = useIsPresent();
  const label = error ? error : saving ? "Saving…" : blocked ? blocked : count === 0 && idleLabel ? idleLabel : `${count} unsaved change${count === 1 ? "" : "s"}`;
  const Icon = error ? CircleAlert : saving ? LoaderCircle : blocked ? TriangleAlert : count ? TriangleAlert : CircleCheck;
  const lift = -(barBottom - BAR_BOTTOM.low);
  // the width glides between the bar's states: the pill is as wide as its content (+ its border), set before the first
  // paint, then every change glides (a page's state can settle a frame after the bar opens: it glides during the fade-in)
  const content = useRef<HTMLDivElement>(null);
  const width = useMotionValue<number | "auto">("auto");
  useLayoutEffect(() => {
    const el = content.current;
    if (!el) return;
    let first = true;
    const measure = () => {
      // offsetWidth: the layout width, unscaled by the entrance's scale (whole pixels; the content ends in 6 px of padding)
      const next = el.offsetWidth + 2;
      if (first || !animated) { width.set(next); first = false; return; }
      animateValue(width, next, { duration: FOLD_S, ease: FOLD_EASE });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [animated, width]);
  return (
    <motion.div role="status" aria-live="polite" data-unsaved data-bar-bottom={barBottom}
      initial={animated ? { opacity: 0, y: lift + 16, scale: 0.97 } : { opacity: 1, y: lift, scale: 1 }}
      animate={{ opacity: 1, y: lift, scale: 1 }}
      exit={animated ? { opacity: 0, y: lift + 16, scale: 0.97 } : { opacity: 0, transition: { duration: 0 } }}
      transition={animated ? { y: SLIDE, opacity: { duration: T.barFade }, scale: { duration: T.barFade } } : { duration: 0 }}
      className="fixed inset-x-0 z-[30] mx-auto flex w-fit max-w-[calc(100vw-32px)] justify-center"
      style={{ bottom: BAR_BOTTOM.low, pointerEvents: present ? undefined : "none" }}>
      <motion.div className="flex justify-center overflow-hidden rounded-full border border-line-strong bg-bg-3 text-[13px] shadow-[0_12px_32px_rgba(0,0,0,.55)]"
        style={{ width }}>
        <div ref={content} className="flex w-max shrink-0 items-center gap-3 py-1.5 pl-4 pr-1.5">
          <Icon className={cn("size-4 shrink-0", error || blocked ? "text-crit" : saving ? "animate-spin text-text-2" : count ? "text-warn" : "text-text-2")} aria-hidden="true" />
          {/* the dot is its own element (owner 2026-11-18) in a group with its own gap, so the space is the same on both
              sides of it, about as wide as around the app's other separators */}
          <span className="flex items-center gap-1.5">
            <span className="whitespace-nowrap text-text-1">{label}</span>
            {note && <span className="hidden text-text-3 min-[1200px]:inline" aria-hidden="true" data-sep>·</span>}
            {note && <span className="hidden whitespace-nowrap text-text-3 min-[1200px]:inline">{note}</span>}
          </span>
          <span className="ml-2 flex items-center gap-1.5">
            <button type="button" onClick={onReset} disabled={saving || count === 0} data-reset
              data-hint="Undo every unsaved change and stay here"
              className="h-8 rounded-full border border-line-strong bg-bg-2 px-3.5 text-[13px] text-text-1 hover:border-text-3 disabled:cursor-not-allowed disabled:opacity-45">{resetLabel ?? (onDiscard ? "Undo changes" : "Reset")}</button>
            {onDiscard && (
              <button type="button" onClick={onDiscard} disabled={saving} data-discard
                data-hint="Undo every unsaved change and close the editor"
                className="h-8 rounded-full px-3 text-[13px] text-text-2 underline-offset-4 hover:text-text-1 hover:underline disabled:opacity-45">Discard and close</button>
            )}
            <button type="button" onClick={onSave} disabled={saving || !!blocked} data-save
              className="h-8 rounded-full bg-cream px-4 text-[13px] font-semibold text-[#081a1b] hover:bg-[#fff0e0] disabled:cursor-not-allowed disabled:opacity-45">{saveLabel}</button>
          </span>
        </div>
      </motion.div>
    </motion.div>
  );
}
