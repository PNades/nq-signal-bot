# Design pass fixes, batch 3 of 3 (owner 2026-11-30)

Built 2026-11-30 on the synthetic panel, waiting for the owner's review. SPEC §13 Q-design-fixes-3. The slow frames on
entering Performance (batch 2's #3 note), and findings 16, 17, 25, 26 and 43 of
`<reports_dir>/design_pass_2026-11-30/report.html`. MASTER.md and the earlier decisions unchanged (data ready before
reveal, the leaving page's scroll never moves, the height glides at 250-270 ms ease-out, critical banners at once, Calm
instant).

Measured as in batches 1 and 2: two scratch synthetic panels side by side (before: 0fd3953; after: this batch),
Playwright Chromium at 1024 × 768, 1280 × 800 and 1440 × 900. Screenshots and raw numbers:
`<reports_dir>/design_pass_2026-11-30/fixes_batch3/` (`before/`, `after/`, `report.html`).

## The slow frames on entering Performance

**What they were.** A Chrome trace of the switch Accounts → Performance: the main thread is light (≈ 190 ms of work in
all, its longest task 59 ms); the time is GPU raster, ≈ 600 ms, but only on the page's **first** draw in a browser
(the second visit rasters ≈ 15 ms). It is the GPU setting up what that page's drawing needs the first time; a kept
browser profile pays it again after a restart (measured). Switching candidate effects off one at a time on a cold
GPU (CSS injected for the test only) found the parts that matter:

| Part | Cold raster saved |
|---|---|
| The stats grid's number tickers: a fade mask on every number, always on | ≈ 150 ms (and the worst frame 283 → ≈ 125 ms) |
| The border beam: a CSS conic gradient on a 1,400-px square, cut to a ring by a CSS mask | ≈ 120 ms |
| The KPI sparklines' draw-in: an SVG clip rectangle growing for 900 ms, re-rastering all six every frame | ≈ 90 ms |
| Everything else on the page (text, cards, charts, shadows, backdrop blur, the footer each < 15 ms) | — |

About 300 ms stays whatever is on screen (measured with every element hidden): that is this headless setup's fixed
cost of a page change, not the page.

**Changes.** The ticker carries its fade mask only while digits roll (each digit cell clips its own strip, so a still
number looks the same). The beam's ring is the spinner showing around an opaque cover the panel's colour (no mask), and
its gradient is painted once on a 2D canvas at 512 px and scaled up (the GPU sees a plain image). The sparklines draw in
by a compositor wipe: two layers sliding in opposite directions, the line painted once.

| Width | Before: cold raster · worst frame · frames > 50 ms | After |
|---|---|---|
| 1024 | 577-591 ms · 150 ms · 4-5 | 307-314 ms · 117-167 ms · 2-3 |
| 1280 | 579-583 ms · 250-317 ms · 3-5 | 333-335 ms · 117-167 ms · 2-3 |
| 1440 | 602-669 ms · 417-467 ms · 2-3 | 332-367 ms · 117-167 ms · 3-5 |

Performance's own share (above the ≈ 300-ms floor) went from ≈ 290 ms to ≈ 35 ms. Repeat visits: 14-21 ms → 10-13 ms.
The page entrance (batch 2's frame-by-frame motion) runs through what is left without jumps.

## Findings

| # | What | Before | After |
|---|---|---|---|
| 16 | Hover hints along a row (top bar) | each one ≈ 550 ms after the pointer arrived, fading in | the first ≈ 558 ms; then 80-114 ms (the pointer's own move), fully visible on its first frame; the old one goes at once (a 300-ms warm window after the last hint closes) |
| 16 | Dock labels across the dock | every label replayed its 150-ms entrance (first frame 0.12-0.15 opacity), up to 3 on screen | the first label after entering the dock fades in; then each appears in one frame, one at a time |
| 17, 43 | Curves, durations, springs | typed by hand in 15+ places, several off MASTER ([0.22, 1, 0.36, 1], springs 360-520 / 30-38); Motion's default easeInOut where only a duration was given; exits as long as entries (menu close 167 ms); the banner off Home left in 381 ms (136 % of its arrival) | `lib/motion.ts`: MASTER §7's four curves, five durations, two springs and the 70 % exit (`enter`, `exit`, `move`, `spring`); the CSS custom properties gained `--ease-emphasized`; menu close 134 ms (open 133); banner exit ≈ 190 ms (fade, then the fold from 60 ms). Calm: every helper gives 0; critical banners still arrive at once. The unlayered `button { transition }` moved into `@layer base`, so a button's own transition utilities win; the duplicated focus block removed |
| 25 | Monte Carlo | width, left and flexBasis animated for 0.8-0.9 s, the ring's dash 0.9 s with delays (≈ 1.3 s): 160-287 layout changes and ≈ 100 dash changes per opening | transform and opacity only (bars scaleX from the left, the label and knob on a translateX track, the ring's arcs turn in and fade in): 0 layout and 0 dash changes; done in 0.49-0.59 s. Same end state (screenshots) |
| 26 | Review replay | one bar every 101.8 ms on average (median 100, 82-133) | 90.0 ms on average (single gaps 83 or 100 ms: each step lands on a 60-Hz frame) |
| 26 | Result card | spring 420 / 22 / 0.9: overshoot 1.6 px of 14 (11.5 %), the opacity dipping after full | MASTER's card spring 260 / 22: 0.74 px (5.3 %; scale 4.5-5.2 %), opacity on its own 220-ms tween, no dip |

## Notes

- The Home glide (270 ms, the owner's gentle-start curve) stays in `lib/glide.ts`, re-exported by `lib/motion.ts`; the
  banners on Home leave on it too, so they keep moving with the scene. The dock's magnification follow-spring (owner
  2026-11-15) is not a transition and stays.
- The page that leaves fades on MASTER's exit curve and the frames on the enter curve (were Motion's easeOut).
- Durations snapped to the nearest token: hints, info boxes and menus 120-160 ms → 150 (`fast`); toasts, panels and
  dialog-like boxes 200-250 → 220 (`base`).
