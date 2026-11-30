// A signed P&L value with its turning arrow (MASTER §3.5 / §13: colour is never alone; the sign and the arrow say it
// too). One component for every place P&L is coloured (design pass 2026-11-30, finding 28: the calendar had arrows,
// the stats grid and the Trades table didn't).
import type { ReactNode } from "react";
import { arrow, pnlClass } from "@/lib/format";
import { cn } from "@/lib/utils";

/** The arrow alone, centred on the figures' height (not on the text baseline, where it sat low). */
export function PnlArrow({ v }: { v: number }) {
  const a = arrow(v);
  return a ? <span className="inline-block self-center translate-y-[-0.04em] text-[0.58em] leading-none" aria-hidden="true">{a}</span> : null;
}

/** The amount after its arrow, in the P&L colour. The box's baseline is the amount's (the arrow is centred on its own,
 *  `self-center`), so text set beside it on a baseline row sits on the amount's baseline (owner 2026-11-24, round 3).
 *  `tone`: false keeps the surrounding colour (a cell that colours itself). */
export function Signed({ v, children, className, tone = true }: { v: number; children: ReactNode; className?: string; tone?: boolean }) {
  return (
    <span className={cn("inline-flex items-baseline gap-1 whitespace-nowrap", tone && pnlClass(v), className)}>
      <PnlArrow v={v} /><span>{children}</span>
    </span>
  );
}
