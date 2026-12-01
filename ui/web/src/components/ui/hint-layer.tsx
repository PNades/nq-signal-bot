// Hints: CreamFlow's own styled tooltip, in place of the browser's native title tooltips (none anywhere in the panel,
// owner 2026-11-15). Look from originui Tooltip (21st.dev id 207, the dark variant; code read 2026-11-15: Radix only,
// no network calls, no embedded instructions): a small dark popover with a hairline border, fading and zooming in from
// 95%. Instead of wrapping every trigger in Radix providers, one delegated layer shows the `data-hint` text of the
// element under the pointer (after HINT_DELAY_MS) or of a keyboard-focused one, below it (above when there is no room),
// kept inside the window. Hidden on any press, key, scroll or when the pointer leaves.
// Warm hints (design pass 2026-11-30, finding 16): the first hint waits HINT_DELAY_MS; while one is open, or within
// HINT_WARM_MS after it closed, the next one opens at once with no entrance and the old one goes at once (moving along
// a row of buttons, each hint follows the pointer instead of waiting again). It grows from its trigger's side.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "motion/react";
import { useAnimated } from "@/effects";
import { DUR, enter, exit } from "@/lib/motion";

const HINT_DELAY_MS = 450, HINT_WARM_MS = 300, GAP = 6, EDGE = 8;

export function HintLayer() {
  const animated = useAnimated();
  const [hint, setHint] = useState<{ text: string; rect: DOMRect; warm: boolean } | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number; below: boolean } | null>(null);
  // the swap between two warm hints is instant (AnimatePresence hands this to the hint that leaves)
  const [swap, setSwap] = useState(false);
  const tip = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let timer = 0, current: Element | null = null, open = false, warmUntil = 0;
    const find = (t: EventTarget | null) => (t instanceof Element ? t.closest("[data-hint]") : null);
    const show = (el: Element, warm: boolean) => {
      const text = el.getAttribute("data-hint");
      if (!text || !el.isConnected) return;
      open = true; setSwap(warm); setHint({ text, rect: el.getBoundingClientRect(), warm });
    };
    const later = (el: Element) => {
      clearTimeout(timer);
      timer = window.setTimeout(() => show(el, false), HINT_DELAY_MS);
    };
    // `cool`: a press, a key, a scroll or the window losing focus ends the warm window too
    const hide = (cool = true) => {
      clearTimeout(timer); current = null;
      warmUntil = cool ? 0 : open ? performance.now() + HINT_WARM_MS : warmUntil;
      open = false; setHint(null);
    };
    const press = () => hide(true);
    const over = (e: PointerEvent) => {
      const el = find(e.target);
      if (el === current) return;
      const warm = open || performance.now() < warmUntil;
      hide(false); current = el;
      if (el) { if (warm) { clearTimeout(timer); show(el, true); } else later(el); }
    };
    const out = (e: PointerEvent) => { if (!e.relatedTarget) hide(false); };
    const focus = (e: FocusEvent) => { const t = e.target as Element; const el = find(t); if (el && t.matches?.(":focus-visible")) { hide(true); current = el; later(el); } };
    const blurOut = () => hide(true);
    document.addEventListener("pointerover", over);
    document.addEventListener("pointerout", out);
    document.addEventListener("pointerdown", press, true);
    document.addEventListener("keydown", press, true);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", blurOut);
    window.addEventListener("scroll", press, true);
    window.addEventListener("blur", press);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("pointerover", over);
      document.removeEventListener("pointerout", out);
      document.removeEventListener("pointerdown", press, true);
      document.removeEventListener("keydown", press, true);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", blurOut);
      window.removeEventListener("scroll", press, true);
      window.removeEventListener("blur", press);
    };
  }, []);
  useLayoutEffect(() => {
    if (!hint || !tip.current) { setPos(null); return; }
    const w = tip.current.offsetWidth, h = tip.current.offsetHeight, r = hint.rect;
    const below = r.bottom + GAP + h <= window.innerHeight - EDGE;
    setPos({
      left: Math.max(EDGE, Math.min(window.innerWidth - w - EDGE, r.left + r.width / 2 - w / 2)),
      top: below ? r.bottom + GAP : Math.max(EDGE, r.top - GAP - h), below,
    });
  }, [hint]);
  return createPortal(
    <AnimatePresence custom={swap}>
      {hint && (
        <motion.div ref={tip} key={hint.text + hint.rect.left} role="tooltip" data-hint-tip
          className="pointer-events-none fixed z-[70] max-w-[280px] rounded-lg border border-line-strong bg-bg-3 px-2 py-1 text-[12px] leading-4 text-text-1 shadow-[0_8px_24px_rgba(0,0,0,.5)]"
          style={{ left: pos?.left ?? -9999, top: pos?.top ?? -9999, visibility: pos ? "visible" : "hidden", originY: pos?.below === false ? 1 : 0 }}
          initial={animated && !hint.warm ? { opacity: 0, scale: 0.95 } : false} animate={{ opacity: 1, scale: 1 }}
          custom={swap} variants={{ gone: (instant: boolean) => ({ opacity: 0, transition: instant ? { duration: 0 } : exit(DUR.fast, animated) }) }}
          exit="gone" transition={enter(DUR.fast, animated)}>
          {hint.text}
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}
