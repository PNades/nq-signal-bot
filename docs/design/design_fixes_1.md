# Design pass fixes, batch 1 of 3 (owner 2026-11-30)

Built 2026-11-30 on the synthetic panel, waiting for the owner's review. SPEC §13 Q-design-fixes-1. Findings by their
number in the design pass's merged list (`<reports_dir>/design_pass_2026-11-30/report.html`): 7, 27, 2, 4, 13, 1, 10,
30, 14, 15, 9, 20. MASTER.md and the owner's earlier decisions are unchanged (Geist Mono, level names on hover, Calm
instant, keyboard-only focus rings, the 900 "cream", data ready before reveal, critical banners at once).

Measured with Playwright on two scratch synthetic panels side by side: the build before the change and the build after
it, each with its own copy of the panel data, at 1024 × 768, 1280 × 800 and 1440 × 900. The numbers were the same at
all three widths unless a row says otherwise. Screenshots and the raw measurements:
`<reports_dir>/design_pass_2026-11-30/fixes_batch1/` (`before/`, `after/`, `report.html`).

| # | What | Before | After |
|---|---|---|---|
| 7 | KILL / FLAT ALL with a dialog open | A Radix dialog's backdrop and the ? sheet's (z 50, blurred, from the top edge) covered the top bar: the hit test at the buttons' centres found the backdrop; the first click on FLAT ALL only closed the dialog (nothing posted); the first click on KILL didn't open its confirm. The palette already started below the bar. | Backdrops and boxes start at 52 px; the risk controls keep the pointer (a Radix dialog turns the page's off); the hit test finds the buttons; the first click on FLAT ALL posts it, on KILL opens the confirm (whose KILL posts), with any of the three dialogs open (a busy dialog is closed too: risk first). The kill confirm (z 70) still covers the bar. |
| 27 | `/emergency` accounts | 9 rows, all "live", 6 of them archived | 3 rows (the accounts that can trade: saved, active, not archived) and "Not listed: 6 archived accounts (they don't trade)." The button keeps SPEC §9b's name FLATTEN ALL. |
| 2 | KPI sparkline colour | the badge's tone: Net P&L's rising line red (rgb 255,123,110, badge −26.6 %), the flat Trades and Max drawdown lines green | its own direction (last point against the first): Net P&L green (rgb 95,211,155), falling lines red, flat lines gold |
| 4 | $ → R | 38-39 different values in 595-616 ms, 19 of them dollars in R ("+21218.14R", "+4640.33R") | 2 values: the old, then the new in the next frame (no roll) |
| 13 | Account switch (Prop, top-bar switcher) | the new name shown over the old account's numbers for 5-6 frames (11 on the first switch from All accounts), then a 578-612-ms roll from one account's numbers to the other's | 0 frames: on Performance the switcher keeps the shown account's name until the new numbers arrive, then both change in the same frame, at once; within one measure (same unit, same account) numbers still roll, now 400 ms (`--d-number`, was 600; the line morph 500 → 400) |
| 1 | Home "Cream" italic | didn't reproduce: 0 of 40 loads (18 warm, 14 cold browser starts, 8 at 6× CPU throttle), measured on the drawn glyphs (the C's slant 0.003-0.013; italic would be ≈ 0.15) | the title's two faces are two single-face font families (`CF Title Upright`, `CF Title Italic`, the same bundled files), so the canvas can't take "Cream" from the italic face; 0 of 18, same slant |
| 10 | Account form units | "Minimum trading days" + "days" + the input's "days" (also Max inactive days, payout days, "Flipping: trades held ≤ s … s") | the label without the unit the input shows |
| 30 | Chart edges | equity price axis: "−$4,000.00" cut in half at the bottom; Review time axis: "7:45" (its "0" cut at the left edge) | price labels that don't fit whole are left out (`entireTextOnly`); the Review chart leaves out a time label within 19 px of its left edge (it comes back when a scroll moves it in) |
| 14 | Calm | dock label fades 133-135 ms (first frame at 15 % opacity) in Calm and under reduced motion; spinners and pings: 1 s infinite in Calm, a 1-ms infinite loop under reduced motion (strobing); the engine ping not tied to Full | the dock label appears and goes at once; no CSS animation runs in Calm; under reduced motion an animation plays once; the engine ping runs in Full only |
| 15 | Calendar day panel (one-trade day) | 652-714 px tall, 356-416 px below the window and 438-498 px under the dock line; open 250 ms, close 266-268 ms | 183 px (sized to its trades, at most down to the dock line), fully inside the window (the page scrolls first when too little of the calendar is in view); open 250 ms on the enter curve, close 175 ms on the exit curve |
| 9 | Account dropdown vs dock | dock z 46 over the dropdown (z 40): "Manage accounts" 105 × 32 px (1024), 280 × 32 (1280), 200 × 32 (1440) behind the dock | the dock and the unsaved-changes bar on the top bar's layer (z 30): every popover draws over them |
| 20 | Border beam, Trades tab idle | 60 restyles a second of the whole tab: 300-303 ms of main-thread work per second, 227-229 ms of it style | the gradient turns on the compositor (a Web Animations rotation of a painted square inside the ring): 6.2-6.6 ms per second (the page without the beam: ≈ 6.7), 0.1 ms style; same look and speeds, the hover speed-up keeps its spring |

## Notes

- **7:** shell.md's z-scale section now says it in words. A Radix modal dialog sets `pointer-events: none` on the page;
  `RiskControls` sets `pointer-events: auto` on itself, and the dialog treats a press there as "close and let the click
  through" (focus stays with the control). Test: `tests/test_ui_risk_controls_dialogs.py` serves the synthetic panel
  from a temporary root and runs `ui/web/scripts/risk_controls_check.mjs` (1024 and 1440 px, three dialogs, both
  controls, 12 cases; against the build before this change 8 of the 12 fail). It is marked `slow`; like the type check
  it needs Node and `ui/web/node_modules`, and also Playwright's Chromium (`npx playwright install chromium`).
- **13:** the page's own Account menu still changes at once (the owner's 2026-11-16 rule: the menus change at once,
  the page body follows its data); only the top bar's name waits, over the numbers it names.
- **1:** the italic "Cream" was seen in the design pass while five reviewers loaded the panel at once; it never
  appeared here, before or after. The change removes the only way an upright font string can draw italic glyphs (two
  faces under one family name); please look once in your own Chrome.
- **27:** renaming the emergency page's FLATTEN ALL to FLAT ALL (the rest of the finding) would change SPEC §9b's wording,
  so it waits for the owner.
- Other findings stay for batches 2 and 3.
