// The main chart (shared component; design-system/coverage.md "main chart"; MASTER.md §3.6, §11; SPEC §9b item 3):
// NQ or ES 1-minute candles on TradingView Lightweight Charts with our own overlay (`overlay.ts`), following a replay
// clock. Toolbar: NQ | ES, the layers (zones, chart lines, highs / lows, nodes, touches), one Focus | Table switch
// (Focus: the chart with the setup's levels at full strength and the rest faint; Table: the same numbers as a table,
// MASTER §11's accessibility fallback) and full screen (F). Owner 2026-11-16 (stage-4 review):
// - each symbol fits its own candles: a switch resets the price scale (a stretched ES axis never blanks NQ);
// - hovering a level, a high / low, a node's orb or a touch shows its facts and price, all of them under the pointer in
//   one card sorted by price (no zones: the setup's zone is in the panel on the right); nothing right of the last bar
//   (where the owner reads candle tops on the crosshair); no OHLC box; the card never covers the price axis;
// - the axis carries only the last price and the trade's entry, stop and target tags.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CandlestickSeries, ColorType, CrosshairMode, LineStyle, createChart, type Coordinate, type IChartApi, type ISeriesApi, type Time, type UTCTimestamp } from "lightweight-charts";
import { Expand, Minimize } from "lucide-react";
import { cn } from "@/lib/utils";
import { price } from "@/lib/format";
import { TH } from "@/lib/table";
import type { Half, Level, MapName, MapSnap } from "@/pages/review/types";
import { clockOf, roleAt, segAt } from "./data";
import { attachWheelZoom } from "./wheelZoom";
import { DEV_VA_COLOR, ReviewOverlay, RIGHT_ROOM_PX, ROLE_COLOR, type Hit, type OrbSeries, type TradeLines } from "./overlay";

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
export const LAYERS = [
  { id: "zones", label: "Zones" }, { id: "lines", label: "Lines" }, { id: "highs", label: "Highs / lows" },
  { id: "nodes", label: "Nodes" }, { id: "touches", label: "Touches" },
] as const;
export type LayerId = (typeof LAYERS)[number]["id"];
export type ChartView = "focus" | "table";
const CHAINS: Record<"NQ" | "ES", MapName[]> = { NQ: ["QQQ", "NDXP"], ES: ["SPY", "SPX"] };
/** Half a time label's width ("07:45" in 12-px Geist Mono is ≈ 37 px) plus 2 px: closer to the left edge, it would be cut. */
const EDGE_LABEL_PX = 21;
/** Axis text: MASTER §4.2 --t-caption (12 px, axis labels in mono; it was 11, design pass 2026-11-30, finding 22). */
const AXIS_FONT_PX = 12;
/** A price tick label closer than this to an axis tag (entry, stop, target, last price) is left out: half a tag's height
 *  (≈ 19 px at 12 px) plus half the label's (12 px) plus 1 px, so no tag ever paints over a tick label (finding 5). */
const TAG_CLEAR_PX = 17;
const fmtPrice = (p: number) => p.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const VISIBLE_BARS = 150;     // bars in view when a card opens (the rest scrolls back to 18:00)
const CARD_W = 300;           // the hover card's width
const TIP_ITEMS = 8;          // objects in one hover card at most
const TIP_PAD = 6;            // the hover card keeps this far inside the chart's pane

/** the chart draws the ORB_TOP largest nodes (|value|, Pika and Barney together) of each ticker at each minute, from
 * that minute's board only (owner 2026-11-16, round 4); `max` stays the whole board's, so sizes and shares are unchanged */
export const ORB_TOP = 5;
export function topNodes(sn: MapSnap): MapSnap {
  if (sn.s.length <= ORB_TOP) return sn;
  const top = [...sn.s].sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]) || a[0] - b[0]).slice(0, ORB_TOP);
  return { ...sn, s: top.sort((a, b) => a[0] - b[0]) };
}

/** a level's role timeline so far, in words (§9b item 3: hovering shows the level's role timeline for the day) */
export function roleStory(l: Level, limit: number, off: number): string[] {
  const out: string[] = [];
  let prev: Level["roles"][number] | null = null;
  for (const r of l.roles) {
    if (r[0] > limit) break;
    const at = clockOf(r[0], off);
    if (!prev) out.push(`${r[1] ?? "no role"} from ${at}`);
    else if (r[2] && !prev[2]) out.push(`crossed ${at} → ${r[1]} (provisional)`);
    else if (r[3] && !prev[3]) out.push(`crossed back ${at}`);
    else if (!r[2] && prev[2] && r[4] > prev[4]) out.push(`flipped ${at} → ${r[1]}`);
    else if (!r[2] && prev[2]) out.push(`reclaimed ${at} → ${r[1]}`);
    else if (r[1] !== prev[1]) out.push(`${r[1]} from ${at}`);
    prev = r;
  }
  return out.length ? out : ["no role yet"];
}

type Tip = { hits: Hit[] } | null;

export function MainChart({ half, inst, off, clock, limit, trade, layers, onLayer, onInst, view, onView, focus = true, focusUids,
  ownZone = null, replay, minHeight = 360 }: {
  half: Half; inst: "NQ" | "ES"; off: number; clock: number; limit: number; trade: TradeLines | null;
  layers: Record<LayerId, boolean>; onLayer: (id: LayerId) => void; onInst: (i: "NQ" | "ES") => void;
  /** the one switch: the chart (Focus) or the table; exactly one is on */
  view: ChartView; onView: (v: ChartView) => void;
  /** with Focus, the setup's own levels and zone at full strength, the rest faint (NQ only) */
  focus?: boolean; focusUids?: Set<string>; ownZone?: string | null;
  /** the replay bar, under the plot */
  replay?: ReactNode; minHeight?: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const plot = useRef<HTMLDivElement>(null);
  const api = useRef<{ chart: IChartApi; series: ISeriesApi<"Candlestick">; overlay: ReviewOverlay; tags: { trade: number[]; last: number | null } } | null>(null);
  // the hover card: React renders it only when the objects under the pointer change; a pointer move only writes its
  // position to the element (`placeTip`), and the chart redraws for the hover only when the highlighted line changes
  const [tip, setTipState] = useState<Tip>(null);
  const tipKeyRef = useRef("");
  const pointer = useRef({ x: 0, y: 0 });
  const hoverRef = useRef<string | null>(null);
  const setTip = (t: Tip) => {
    const k = t ? t.hits.map((h) => h.key).join(",") : "";
    if (k !== tipKeyRef.current) { tipKeyRef.current = k; setTipState(t); }
  };
  const setHover = (uid: string | null) => {
    if (uid !== hoverRef.current) { hoverRef.current = uid; api.current?.overlay.set({ hover: uid }); }
  };
  const [full, setFull] = useState(false);
  const table = view === "table";
  const bars = half.bars[inst];
  const shown = useMemo(() => bars.filter((b) => b[0] <= clock), [bars, clock]);
  const orbs: OrbSeries[] = useMemo(() => CHAINS[inst].map((m) => ({ chain: m, snaps: (half.maps[m] ?? []).map(topNodes) })), [half, inst]);
  const kings = useMemo(() => CHAINS[inst].flatMap((m) => (half.kings[m] ?? []).map((k) => [k[0], k[1], k[2], m] as [number, number, number, string])), [half, inst]);
  const lastShown = useRef<{ inst: string; n: number; first: number } | null>(null);
  // what the pointer reads (without re-subscribing)
  const stateRef = useRef({ levels: [] as Level[], limit: 0, off });
  stateRef.current = { levels: half.levels[inst], limit, off };

  // the chart, once
  useEffect(() => {
    const el = plot.current;
    if (!el) return;
    // the latest bar time whose label would be cut at the left edge (onRange below keeps it current); time-axis labels:
    // none at or left of it, the library's own format otherwise (null)
    const edgeCut = { t: -Infinity };
    const edgeTick = (t: Time) => (typeof t === "number" && t <= edgeCut.t ? "" : null);
    // the price axis (finding 5): tick labels near a tag are left out; the tags' prices live in `tags` (the trade's lines
    // and the last close), and a change of either rebuilds the ticks (priceScale().applyOptions({}))
    const tags = { trade: [] as number[], last: null as number | null };
    let candles: ISeriesApi<"Candlestick"> | null = null;
    const tickLabels = (prices: number[]) => {
      const s = candles;
      if (!s) return prices.map(fmtPrice);
      const at = [...tags.trade, ...(tags.last === null ? [] : [tags.last])].map((p) => s.priceToCoordinate(p)).filter((y): y is Coordinate => y !== null);
      let hidden = 0;
      const out = prices.map((p) => {
        const y = s.priceToCoordinate(p);
        if (y !== null && at.some((t) => Math.abs(t - y) < TAG_CLEAR_PX)) { hidden++; return ""; }
        return fmtPrice(p);
      });
      box.current?.setAttribute("data-axis-hidden", String(hidden));
      return out;
    };
    const chart = createChart(el, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: css("--color-text-3"), fontFamily: "Geist Mono Variable, monospace", fontSize: AXIS_FONT_PX, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: css("--color-line-chart") } },
      // entireTextOnly: a price label that wouldn't fit whole at the top or bottom edge is left out (design pass 2026-11-30)
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.08 }, entireTextOnly: true },
      timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false, rightOffsetPixels: RIGHT_ROOM_PX, shiftVisibleRangeOnNewBar: true,
        tickMarkFormatter: edgeTick },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(255,224,194,.4)", style: LineStyle.Dashed, labelBackgroundColor: css("--color-bg-3") },
        horzLine: { color: "rgba(255,224,194,.4)", style: LineStyle.Dashed, labelBackgroundColor: css("--color-bg-3") },
      },
      localization: { priceFormatter: fmtPrice, tickmarksPriceFormatter: tickLabels },
      // the wheel and trackpad zoom is ours (wheelZoom.ts, owner 2026-11-24): further per trackpad gesture, a mouse notch
      // still comfortable; drag, axis drag and touch pinch stay the library's
      handleScale: { mouseWheel: false },
    });
    const detachZoom = attachWheelZoom(chart, el);
    // the time axis's left edge (design pass 2026-11-30, finding 30): the library draws each time label centred on its
    // bar, so a label within half its width of the left edge was cut ("07:45" read "7:45"); those labels are left out
    // until a scroll moves them in. The cut-off time follows every scroll and zoom (the formatter is re-applied only
    // when it changes, which also clears the library's label cache).
    const onRange = () => {
      const t = chart.timeScale().coordinateToTime(EDGE_LABEL_PX);
      const cut = typeof t === "number" ? t : -Infinity;
      if (cut === edgeCut.t) return;
      edgeCut.t = cut;
      chart.applyOptions({ timeScale: { tickMarkFormatter: edgeTick } });
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);
    const series = chart.addSeries(CandlestickSeries, {
      upColor: css("--color-candle-up"), downColor: css("--color-candle-down"), borderUpColor: css("--color-candle-up"),
      borderDownColor: "#9AA8F0", wickUpColor: "rgba(239,230,210,.75)", wickDownColor: "rgba(132,148,230,.85)",
      priceLineVisible: false, lastValueVisible: true,
    });
    candles = series;
    const overlay = new ReviewOverlay({ clock: 0, limit: 0, barTimes: [], levels: [], zones: [], touches: [], kings: [], orbs: [], trade: null, devVa: null, layers: {}, hover: null,
      focusUids: new Set(), ownZone: null, focus: false });
    series.attachPrimitive(overlay);
    api.current = { chart, series, overlay, tags };
    (window as unknown as { __cfOverlay?: ReviewOverlay }).__cfOverlay = overlay;   // the stage-4 shoot script reads it
    const onMove = (p: Parameters<Parameters<IChartApi["subscribeCrosshairMove"]>[0]>[0]) => {
      const a = api.current;
      if (!a) return;
      const right = a.overlay.lastBarRight();
      // nothing in the empty room right of the last bar (the owner reads candle tops there on the crosshair)
      if (!p.point || (right != null && p.point.x > right)) { setTip(null); setHover(null); return; }
      const hits = a.overlay.hitsAt(p.point.x, p.point.y);
      const lv = hits.find((h) => h.kind === "level");
      setHover(lv ? lv.key.slice(2) : null);
      pointer.current = { x: p.point.x, y: p.point.y };
      setTip(hits.length ? { hits } : null);
      placeTip();
    };
    // at most one pointer update per animation frame (the chart can report several moves in one frame)
    let pending: Parameters<typeof onMove>[0] | null = null, raf = 0;
    const onMoveFrame = (p: Parameters<typeof onMove>[0]) => {
      pending = p;
      if (!raf) raf = requestAnimationFrame(() => { raf = 0; const q = pending; pending = null; if (q) onMove(q); });
    };
    chart.subscribeCrosshairMove(onMoveFrame);
    // the attribution link (kept: its licence) carries a native title; the panel shows hints in its own tooltip instead
    const hintTitles = () => el.querySelectorAll<HTMLElement>("[title]").forEach((n) => { n.setAttribute("data-hint", n.getAttribute("title") ?? ""); n.removeAttribute("title"); });
    hintTitles();
    const mo = new MutationObserver(hintTitles);
    mo.observe(el, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
    const onFs = () => setFull(document.fullscreenElement === box.current);
    document.addEventListener("fullscreenchange", onFs);
    // let go of the chart before removing it: its last crosshair event must not reach a removed chart
    return () => { api.current = null; detachZoom(); chart.timeScale().unsubscribeVisibleLogicalRangeChange(onRange); cancelAnimationFrame(raf); chart.unsubscribeCrosshairMove(onMoveFrame); mo.disconnect(); document.removeEventListener("fullscreenchange", onFs); chart.remove(); };
  }, []);

  // bars: the whole set on an instrument or card change, one bar at a time while the replay steps on
  useEffect(() => {
    const a = api.current;
    if (!a) return;
    const data = shown.map((b) => ({ time: (b[0] + off) as UTCTimestamp, open: b[1], high: b[2], low: b[3], close: b[4] }));
    const prev = lastShown.current;
    const switched = !prev || prev.inst !== inst || prev.first !== (shown[0]?.[0] ?? 0);
    const sameRun = !switched && data.length >= prev!.n && data.length - prev!.n <= 2 && prev!.n > 0;
    if (sameRun) {
      for (let i = Math.max(0, prev!.n - 1); i < data.length; i++) a.series.update(data[i]);
    } else {
      // each symbol fits its own candles: a price axis stretched or squashed on the other symbol (which turns autoscale
      // off) is reset, so a switch never leaves the chart blank (owner 2026-11-16)
      if (switched) a.series.priceScale().applyOptions({ autoScale: true });
      a.series.setData(data);
      const n = data.length;
      if (switched) {
        const ts = a.chart.timeScale(), wpx = Math.max(200, ts.width()), room = RIGHT_ROOM_PX / Math.max(1, wpx - RIGHT_ROOM_PX) * VISIBLE_BARS;
        ts.setVisibleLogicalRange({ from: Math.max(0, n - VISIBLE_BARS), to: n - 1 + room });
      }
    }
    lastShown.current = { inst, n: data.length, first: shown[0]?.[0] ?? 0 };
    // the last price's tag moved: the tick labels around it are worked out again
    const lastClose = data.length ? data[data.length - 1].close : null;
    if (lastClose !== a.tags.last) { a.tags.last = lastClose; a.series.priceScale().applyOptions({}); }
    a.overlay.set({ barTimes: shown.map((b) => b[0]) });
    setTip(null);
  }, [shown, inst, off]);

  // the axis tags: the trade's entry, stop and target (the lines themselves are the overlay's, from the decision on)
  useEffect(() => {
    const a = api.current;
    if (!a || !trade || inst !== "NQ") return;
    const mk = (price: number | null, color: string, title: string) => price == null ? null : a.series.createPriceLine({ price, color, lineVisible: false, axisLabelVisible: true, title });
    const lines = [mk(trade.target, "#5FD39B", "target"), mk(trade.stop, "#FF4F4F", "stop"), mk(trade.entry, "#FFE0C2", "entry")];
    a.tags.trade = [trade.target, trade.stop, trade.entry].filter((x): x is number => x != null);
    a.series.priceScale().applyOptions({});
    // on unmount the chart is removed first (the effect above): its series is gone with it, nothing to remove
    return () => { if (api.current !== a) return; for (const l of lines) if (l) a.series.removePriceLine(l); a.tags.trade = []; a.series.priceScale().applyOptions({}); };
  }, [trade, inst]);

  // the overlay
  useEffect(() => {
    api.current?.overlay.set({ clock, limit, levels: half.levels[inst], zones: inst === "NQ" ? half.zones : [],
      touches: inst === "NQ" ? half.events : [], kings, orbs,
      trade: inst === "NQ" ? trade : null, devVa: inst === "NQ" ? half.dev_va ?? null : null, layers, focus: focus && inst === "NQ", focusUids: focusUids ?? new Set(), ownZone });
  }, [half, inst, clock, limit, orbs, kings, trade, layers, focus, focusUids, ownZone]);

  const toggleFull = () => {
    const el = box.current;
    if (!el) return;
    if (document.fullscreenElement) void document.exitFullscreen(); else void el.requestFullscreen?.();
  };

  const tableRows = useMemo(() => {
    const last = shown[shown.length - 1]?.[4] ?? 0;
    return half.levels[inst].map((l) => ({ l, band: segAt(l, clock), r: roleAt(l.roles, clock) }))
      .filter((x) => x.band).map((x) => ({ ...x, mid: (x.band![0] + x.band![1]) / 2 }))
      .sort((a, b) => b.mid - a.mid).map((x) => ({ ...x, dist: x.mid - last }));
  }, [half, inst, clock, shown]);
  // the developing VAH / VAL at the clock (no role, no timeline), listed above the levels in the Table
  const devRows = useMemo(() => {
    const dv = inst === "NQ" ? half.dev_va : undefined, last = shown[shown.length - 1]?.[4] ?? 0;
    if (!dv) return [];
    const out: { k: "vah" | "val"; name: string; p: number; dist: number }[] = [];
    for (const k of ["vah", "val"] as const) {
      let s: (typeof dv)[typeof k][number] | undefined;
      for (const x of dv[k]) { if (x[0] <= clock) s = x; else break; }
      if (s && clock < s[1]) out.push({ k, name: k === "vah" ? "dev VAH" : "dev VAL", p: s[2], dist: s[2] - last });
    }
    return out;
  }, [half, inst, clock, shown]);

  // the hover card (owner 2026-11-16, round 4): measured before it is painted, then placed right or left, below or
  // above the pointer, wherever it fits whole inside the chart's pane (never over the price axis or the time axis);
  // a card taller than the pane shows each level's latest role events with "+n earlier" (the Table has them all), then
  // fewer objects ("+n more here")
  const tipEl = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState<{ cap: number; items: number; w: number; h: number; ready: boolean }>({ cap: Infinity, items: TIP_ITEMS, w: 0, h: 0, ready: false });
  // measured again only when what the card shows changes; a pointer move just places the measured card (no re-render loop)
  const hitsKey = tip ? tip.hits.map((h) => h.key).join(",") : "";
  const fitRef = useRef(fit);
  fitRef.current = fit;
  useLayoutEffect(() => { setFit({ cap: Infinity, items: TIP_ITEMS, w: 0, h: 0, ready: false }); }, [hitsKey]);
  useLayoutEffect(() => {
    const el = tipEl.current, a = api.current;
    if (!tip || !el || !a || fit.ready) return;
    const paneH = a.chart.paneSize().height, w = el.offsetWidth, h = el.offsetHeight;
    if (h > paneH - 2 * TIP_PAD) {
      const longest = Math.max(0, ...Array.from(el.querySelectorAll("[data-tip-item]")).map((n) => Number(n.getAttribute("data-story") ?? 0)));
      if (fit.cap === Infinity && longest > 1) { setFit((f) => ({ ...f, cap: Math.min(longest - 1, 4) })); return; }
      if (fit.cap > 1 && fit.cap !== Infinity) { setFit((f) => ({ ...f, cap: f.cap - 1 })); return; }
      if (fit.items > 1) { setFit((f) => ({ ...f, items: f.items - 1 })); return; }
    }
    setFit((f) => ({ ...f, w, h, ready: true }));
  }, [tip, fit]);
  /** put the measured card beside the pointer: right or left, below or above, wherever it fits whole in the pane */
  function placeTip() {
    const el = tipEl.current, a = api.current, f = fitRef.current;
    if (!el || !a || !f.ready) return;
    const pane = a.chart.paneSize(), gap = 14, { w, h } = f, { x, y } = pointer.current;
    const xs = [x + gap, x - gap - w], ys = [y + gap, y - gap - h];
    const inX = (v: number) => v >= TIP_PAD && v + w <= pane.width - TIP_PAD, inY = (v: number) => v >= TIP_PAD && v + h <= pane.height - TIP_PAD;
    el.style.left = `${xs.find(inX) ?? Math.max(TIP_PAD, Math.min(pane.width - TIP_PAD - w, xs[0]))}px`;
    el.style.top = `${ys.find(inY) ?? Math.max(TIP_PAD, Math.min(pane.height - TIP_PAD - h, ys[0]))}px`;
  }
  useLayoutEffect(() => { if (fit.ready) placeTip(); });

  return (
    <div ref={box} id="cf-main-chart" className={cn("relative flex h-full flex-col bg-bg-1", full && "h-screen p-3")} data-chart>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2" role="toolbar" aria-label="Chart">
        <div className="flex rounded-full border border-line-strong p-0.5" role="radiogroup" aria-label="Instrument">
          {(["NQ", "ES"] as const).map((i) => (
            <button key={i} type="button" role="radio" aria-checked={inst === i} onClick={() => onInst(i)} data-inst={i}
              className={cn("h-7 rounded-full px-3 font-mono text-[12px]", inst === i ? "bg-caramel text-cream" : "text-text-2 hover:text-text-1")}>{i}</button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1" aria-label="Layers">
          {LAYERS.map((l) => (
            <button key={l.id} type="button" aria-pressed={layers[l.id]} onClick={() => onLayer(l.id)} data-layer={l.id}
              className={cn("h-7 rounded-full border px-2.5 text-[12px]", layers[l.id] ? "border-line-strong bg-bg-3 text-text-1" : "border-transparent text-text-3 hover:text-text-2")}>{l.label}</button>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-1">
          <div className="flex rounded-full border border-line-strong p-0.5" role="radiogroup" aria-label="Chart or table" data-view-switch>
            {([["focus", "Focus", "The chart: the setup's zone, its levels and the target at full strength, the rest faint (A: every level at full strength)"],
               ["table", "Table", "The same numbers as a table"]] as const).map(([v, label, hint]) => (
              <button key={v} type="button" role="radio" aria-checked={view === v} onClick={() => onView(v)} data-view={v} data-hint={hint}
                className={cn("h-7 rounded-full px-3 text-[12px]", view === v ? "bg-caramel text-cream" : "text-text-2 hover:text-text-1")}>{label}</button>
            ))}
          </div>
          <button type="button" onClick={toggleFull} data-hint={full ? "Leave full screen (F)" : "Full screen (F)"} aria-label="Full screen"
            className="inline-flex size-7 items-center justify-center rounded-full text-text-2 hover:bg-bg-3 hover:text-text-1">
            {full ? <Minimize className="size-4" aria-hidden="true" /> : <Expand className="size-4" aria-hidden="true" />}
          </button>
        </div>
      </div>
      <div className="relative min-h-0 flex-1" style={{ minHeight: full ? undefined : minHeight }} onPointerLeave={() => setTip(null)}>
        <div ref={plot} className={cn("absolute inset-0", table && "invisible")} data-plot />
        {tip && !table && (
          <div ref={tipEl} className="pointer-events-none absolute z-20 rounded-sm border border-line-strong bg-bg-3 px-3 py-2 shadow-[0_12px_32px_rgba(0,0,0,.55)]"
            style={{ left: 0, top: 0, width: CARD_W, visibility: fit.ready ? "visible" : "hidden" }} data-tip>
            {tip.hits.slice(0, fit.items).map((h, i) => {
              const lv = h.kind === "level" ? stateRef.current.levels.find((l) => `l:${l.uid}` === h.key) : null;
              const story = lv ? roleStory(lv, stateRef.current.limit, stateRef.current.off) : [];
              const all = story.length === 1 && story[0] === "no role yet" ? [] : story;   // the state line already says so
              const shown = all.length > fit.cap ? all.slice(all.length - fit.cap) : all;
              return (
                <div key={h.key} className={cn("text-[12px]", i > 0 && "mt-2 border-t border-line pt-2")} data-tip-item={h.kind} data-story={all.length}>
                  <div className="flex items-center gap-1.5"><span className="size-2 shrink-0 rounded-full" style={{ background: h.color }} aria-hidden="true" />
                    <span className="truncate font-medium text-text-1">{h.title}</span></div>
                  <div className="mt-0.5 font-mono text-text-1">{h.lines[0]}</div>
                  {h.lines.slice(1).map((t, k) => <div key={k} className="text-text-2">{t}</div>)}
                  {all.length > shown.length && <div className="text-text-3" data-earlier>+{all.length - shown.length} earlier (all in the Table)</div>}
                  {shown.map((t, k) => <div key={`s${k}`} className="text-text-2">{t}</div>)}
                </div>
              );
            })}
            {tip.hits.length > fit.items && <div className="mt-2 text-[12px] text-text-3">+{tip.hits.length - fit.items} more here</div>}
          </div>
        )}
        {table && (
          <div className="absolute inset-0 overflow-auto" data-chart-table>
            <table className="w-full border-collapse text-[12px]">
              <thead className="sticky top-0 bg-bg-2 text-left text-text-3">
                {/* the shared header style (lib/table.ts); price columns right-aligned with their numbers (findings 18, 35) */}
                <tr>{["Level", "Role", "State", "Band", "From price", "Timeline"].map((h) => <th key={h} className={cn(TH, (h === "Band" || h === "From price") && "text-right")}>{h}</th>)}</tr>
              </thead>
              <tbody className="font-mono">
                {devRows.map(({ k, name, p, dist }) => (
                  <tr key={`devva-${k}`} className="border-t border-line" data-devva-row={k}>
                    <td className="px-3 py-1.5" style={{ color: DEV_VA_COLOR }}>{name}</td>
                    <td className="px-3 py-1.5 text-text-3">—</td>
                    <td className="px-3 py-1.5 text-text-2">developing</td>
                    <td className="whitespace-nowrap px-3 py-1.5 text-right text-text-2">{price(p)}</td>
                    <td className="whitespace-nowrap px-3 py-1.5 text-right text-text-2">{dist > 0 ? "+" : dist < 0 ? "−" : ""}{price(Math.abs(dist))}</td>
                    <td className="px-3 py-1.5 font-sans text-text-2" data-timeline>today's value area, as of the clock</td>
                  </tr>
                ))}
                {tableRows.map(({ l, band, r, dist }) => (
                  <tr key={l.uid} className="border-t border-line">
                    <td className="px-3 py-1.5 text-text-1">{l.label}</td>
                    <td className="px-3 py-1.5" style={{ color: ROLE_COLOR[r?.[1] ?? "none"] }}>{r?.[1] ?? "—"}</td>
                    <td className="px-3 py-1.5 text-text-2">{r ? (r[2] ? (r[3] ? "provisional, crossed back" : "provisional") : r[4] ? `flipped ×${r[4]}` : "original") : "—"}</td>
                    <td className="whitespace-nowrap px-3 py-1.5 text-right text-text-2">{price(band![0])} – {price(band![1])}</td>
                    <td className="whitespace-nowrap px-3 py-1.5 text-right text-text-2">{dist > 0 ? "+" : dist < 0 ? "−" : ""}{price(Math.abs(dist))}</td>
                    <td className="px-3 py-1.5 font-sans text-text-2" data-timeline>{roleStory(l, Math.min(limit, clock + 60), off).join(" · ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {/* the replay bar under the chart (owner 2026-11-16, round 3: back at the bottom; the dock may cover it) */}
      {replay}
    </div>
  );
}

export type { Time };
