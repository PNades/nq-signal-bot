# Design pass follow-up: b724fe9's motion back, and items 1, 3-7 (owner 2026-11-30)

Built 2026-11-30 on the synthetic panel, waiting for the owner's review. SPEC §13 Q-design-followup. Proof and
screenshots: `<reports_dir>/design_pass_2026-11-30/followup/report.html` (`ref/` = b724fe9, `after/` = this build,
`before/` = 52ed988, batch 3 on main). Measured as in batches 1-3: scratch synthetic panels side by side, Playwright
Chromium (GPU) at 1024 × 768, 1280 × 800 and 1440 × 900; every timeline read every frame, times from the key press or
click; film strips from a screencast (the frame on screen at 0, 33, 67 … 500 ms).

## Item 2: the motion as approved at b724fe9 (UI polish round 3)

`ui/web/src/lib/motion.ts` stays the one place the curves, durations and springs live, now with b724fe9's values: the
curves (standard, enter, exit, emphasized, and b724fe9's own: the roll's `show`, the chip's `flight`, hold-to-confirm's
`release`, the busy bar's `sweep`), the durations by what moves (`T`: page in 320 / out 200 / frame fade 240 ms, hints
120 / 80, menus 160 / 120 (Performance's 140), toasts 220 / 150, the unsaved bar 220 slide + 180 fade, the account
swap 220 / 150, panels 200, the calendar 240 / day panel 250, banners 220 in, out 160 fade + 260 fold after 140,
the roll 600, morph 500, draw-in 900, Monte Carlo 900 / 800 …) and b724fe9's springs one by one (pill, dock, bell,
palette and its rows and highlight, segmented control, slider, the ? sheet, the result card 420 / 22 / 0.9). Exits are
b724fe9's own (the 70 % exit share is gone). Every component reads them through `tw(...)` / `spring(...)`, which are
instant in Calm. MASTER.md is unchanged; where MASTER §7's grid differs from b724fe9, `lib/motion.ts` follows b724fe9.

Taken back from the design pass (all motion): the frame-paced page change (`shell/PageMotion.tsx`, batch 2 finding 3:
it drew the leaving page 15 px to the side and held the footer; deleted), MASTER §7's grid and 70 % exits (batch 3,
17/43), the warm hints and dock labels (16), the popups' origins (batch 2, 38), Monte Carlo on transforms (25: width,
left, flexBasis and the ring's dash again, 0.8-0.9 s), the Review replay's frame loop and MASTER's card spring (26), the
roll at 400 ms (batch 1, 4), the buttons' transition in `@layer base` (43: unlayered again, as at b724fe9).

Kept, as the owner listed: KILL and FLAT ALL above every dialog, no mixed units or accounts in numbers (the swap at once
when the measure changes), Calm fully instant (CSS animations off, the dock label and the engine ping still), the
spacing, alignment, type and contrast fixes, and Performance's cheaper first draw (the tickers' mask only while rolling,
the beam's canvas comets, the sparklines' compositor wipe). Also kept: the duplicated CSS block stays removed, and the
footer fades once per height glide (batch 2, 24; b724fe9 restarted it mid-glide).

Measured against b724fe9 (report, item 2): from the key press, every page change ends within a frame or two of
b724fe9 at all three widths (Home → Accounts: old page out 199-207 vs 203-213 ms, new page in 282-289 vs 279-292 ms
from its first frame; Accounts → Home: old page gone 248-253 vs 240-244 ms; leaving at the footer: old page gone
390-407 vs 377-388 ms, the scroll never moves before it is gone; the account switch's crossfade ends 433-454 vs
432-437 ms). The Performance tab switch's crossfade and glide are the same code; on b724fe9 they ran after one long
frozen frame (374 ms at 1024: its slow first draw of the Drawdown tab, fixed by batch 3 and kept).

## Item 1: the dock labels

A `//` comment written between JSX tags (batch 1's Calm note) rendered as text beside every label. Now a JSX comment;
a test scans every `.tsx` for a comment line between a tag's `>` and the next `<`.

## Item 3: the scrollbar space

Every page, Home included, keeps the same space (`scrollbar-gutter: stable both-edges` on the one scroll area; measured
1,250 of 1,280 px on every page, also on batch 3). The sideways jump came from the page change: batch 2 lifted the
leaving page out of the flow at its offset inside an already offset box, so it sat at 30 px instead of 15 for the
whole change. b724fe9's page change is back: 15 px throughout.

## Item 4: leaving a page scrolled to the footer

Back to b724fe9's: the leaving page, footer included, fades out where it is; its scroll never moves until it is gone.
Batch 3 kept the footer fully drawn ~40-120 ms longer and the page went ~80-90 ms later (old page gone 327-336 ms →
243-250 ms; b724fe9 243-254 ms).

## Item 5: the account editor's bar

It sat inside the editor's sliding layer (a fixed element inside a transformed one): laid out ~2,900 px down while the
editor slid in, then on screen at once; gone at once on close. Now `UnsavedBarHost` (in `components/ui/unsaved-changes.tsx`,
mounted once in `main.tsx` before the dock) draws the app's one bar outside the pages; a page's `<UnsavedChanges>` only
hands it its state, and closes it when the page or the editor it sits in leaves (`PagePresence` around the pages frame
and each page). The bar slides and fades in and out with b724fe9's motion (220-ms slide on the ease-out curve, 180-ms
fade and scale), and its width glides between its states with the height glide's 250 ms ease-out (a page's state can
settle a frame after the bar opens: it glides during the fade-in). Settings uses the same bar.

## Item 6: the Live summary

Every group's label, value and note 6 px apart (clear space between the letters, as the stop groups had; the 20-px
values sit in 24-px lines with their margins carrying the difference), 17 px between groups, the "balance, floor and
lives left …" line 21 / 21 px between its dividers and the issue list ("same-URL check …") 22 / 22 px between its
divider and the box's edge. Measured at all three widths.

## Item 7: the account switcher after the breadcrumb

Replaces batch 2's fixed slot (12). The switcher's edge is 17.0 px after the breadcrumb's last letter, as the breadcrumb
is 17.0 px after the wordmark. The breadcrumb's width follows the page's name (fractional, measured) and glides with the
page change's rise (320 ms, standard curve) when the name changes length, so the switcher glides to its new place
(≈ 285 ms measured from its first moved frame); the text is clipped to the gliding width. Calm: at once. Below 1180 px
the breadcrumb is hidden (as before) and the switcher follows the wordmark.

## Tests

`tests/test_ui_followup_motion.py` (new); batches 1-3's tests updated where the follow-up took their motion back
(`test_ui_design_fixes_1.py`, `_2.py`, `_3.py`).
