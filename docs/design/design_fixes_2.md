# Design pass fixes, batch 2 of 3 (owner 2026-11-30)

Built 2026-11-30 on the synthetic panel, waiting for the owner's review. SPEC §13 Q-design-fixes-2. First the batch-1
follow-up: the emergency page's button is FLAT ALL, the same name as everywhere (SPEC §9b updated); the Performance page's
own Account menu still changes at once (owner). Then findings 3, 5, 11, 12, 18, 21, 22, 24, 28, 29, 31, 32, 34, 35, 36,
37, 38, 39, 40, 41, 42 of `<reports_dir>/design_pass_2026-11-30/report.html`. MASTER.md and the earlier decisions
unchanged.

Measured as in batch 1: two scratch synthetic panels side by side (the build before the change, 6e8ff63, and the
build after it), Playwright Chromium at 1024 × 768, 1280 × 800 and 1440 × 900; the same at all three widths unless a
row says otherwise. Screenshots and raw numbers: `<reports_dir>/design_pass_2026-11-30/fixes_batch2/`
(`before/`, `after/`, `report.html`).

| # | What | Before | After |
|---|---|---|---|
| 3 | Page changes: the first frame the next page is drawn | heavy pages (Performance, Review, Home → Performance) appeared already 1.8-4.4 px into the 8-px rise, the leaving page at 0.89-0.99; Performance → Home started its fade at 0.05-0.09 | every change: the next page at its starting point (opacity 0, 8 px down) and the leaving page at 1.00 (2 runs × 5 changes × 3 widths); then both run their full time, frame by frame, one frame counting at most 34 ms (`shell/PageMotion.tsx`) |
| 5 | Review chart: axis tags over tick labels | the stop and last-price tags painted over 21,480.00 / 21,470.00 | 2-3 tick labels next to a tag left out; none painted over (screenshots) |
| 11 | Page width and title position | title x at 1440: Accounts / Settings 112, Gameplan 52, Review / Performance 47; at 1920: 352 / 292 / 152; Performance's title y 154 (others 156) | x 47 at 1440 and 152 at 1920 on every page, y 156 everywhere (one `PAGE_COLUMN`, 1,680 px; Performance uses the shared `PageHeader`) |
| 12 | Account switcher x | 318.9 (Review) to 358.5 (Performance) at 1280 and 1440 | 358.5 on every page (the breadcrumb's slot is as wide as the longest page name) |
| 18 | Prices | Review table "21460.00", "21503.50 – 21520.50", left-aligned; day panel "21003.75 → 21044.50" | "21,460.00", "21,503.50 – 21,520.50", right-aligned; "21,003.75 → 21,044.50" |
| 21 | Performance eyebrow scramble | the eyebrow started empty (0 px high), then 16 px: the page dropped 15.6-15.8 px in one frame | always 16 px (the scramble starts full length); largest one-frame move of the title 2.1 px (the rise) |
| 22 | Text under the scale (rendered, per page, the account list open) | 70-75 elements (10 px "MF", "EVAL", key badges; 10.5 px footer lines; 11 / 11.5 px sentences) | 0-3 per page outside Performance: only keycaps (Ctrl K, Enter, ↑ ↓) and the P&L arrow glyphs; Performance also its approved 10.5-px eyebrows. 108 sizes changed in the code: under 11 px → 11 (mono uppercase labels, chips, keycaps) or 12 (lowercase chips, sentences), 11.5 → 12, 11-px sentences, captions and legends → 12; the chart axes 11 → 12 (`--t-caption`) |
| 29 | Section titles | 24/28 (form, Settings), 22/28 (Drawdown), 26/26 (calendar), 24/24 (day panel date), 26/30 (dialogs), 28/29.4 (KILL confirm) | 26/30 everywhere (the `t-h2` utility); the day panel's date 26 px on its own line height (round 3's spacing) |
| 24 | Footer fade during a tab's height glide | 1 → 0.35 → 0.71 → 0.35 → 1 (restarted once) | 1 → 0.35 → 1, once per glide |
| 28 | P&L arrows | none in the stats grid or the Trades table | ▲ / ▼ on every coloured value: Net, average and largest win / loss, Trades' Net $ and Net R (`components/ui/signed.tsx`, the calendar's too) |
| 31 | Tab through the account form | 9 of 40 stops under the dock or below the window at 1024 and 1280, 4 at 1440 | 0 (`scroll-padding-bottom` on the page area) |
| 32 | Date block over "At this point" | 66 % covered at 1024 | the block hides below 1,100 px (was 900); 0 % at 1280 and 1440, as before |
| 34 | Cursors | the arrow on every button (17-18 on Accounts) | the hand on everything pressable, not-allowed when disabled (one base rule) |
| 35 | Table headers | Trades: Geist 13 px, mixed case, 500; Review: mono 11 px uppercase on bg-1 | one style everywhere (`lib/table.ts`: the eyebrow), header on bg-2; Trades' Size column in mono |
| 36 | Footer details line | 0.45 opacity, 3.84:1 | 0.55, 5.16:1 (the 900 "cream" untouched) |
| 37 | Ctrl K chip border | `line`, 1.06:1 | `line-strong`, 1.94:1 (like the status pill and the Effects toggle) |
| 38 | Popup origins | info box and bell panel scaled from their own centre | the info box from the icon (its centre on the box's near edge, above or below), the bell panel from its top-right corner |
| 39 | Account form | "Reset" and "Discard" looked the same; with Max drawdown 0 the summary blanked ("doesn't parse yet") | "Undo changes" (outlined) and "Discard and close" (a text button); the summary keeps its last parsed numbers, dimmed, under "The last numbers that parsed: fix the marked fields to update them." |
| 40 | Home's Live node | showed key "1" (which opens Home) | no key until Live exists (it takes 2 at step 21) |
| 41 | Settings straggler | "thresholds yourself." alone, 7 % of the line (1280, 1440) | none (`text-wrap: pretty` on paragraphs) |
| 42 | Error boxes | a side bar on a rounded box (account form's error summary, Gameplan's flagged cells) | square, like the banners |

## Notes

- **3:** after the clean first frame, Performance still paints a few heavy frames (120-260 ms each in headless
  Chromium; the build before the change has the same ones, about 240 ms). With the 34-ms step the motion slows through
  them instead of skipping ahead; making those frames lighter is separate work (the pass's "cut the mount cost of the
  heavy pages"). AnimatePresence's `popLayout` didn't reach the new wrapper, so it lifts the leaving page out of the
  layout itself, in the same commit.
- **22:** half-pixel sizes above 12 px (12.5, 13.5) are on no scale step either; they weren't part of finding 22 and are
  unchanged. Say if you want them on the scale too.
- **32:** like the dock, scrolled content still passes under the date block from 1,100 px up.
- Other findings stay for batch 3.
