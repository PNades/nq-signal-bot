# The save bar's gap and the missing-fields message (owner 2026-12-01)

Built 2026-12-01 on the synthetic panel, waiting for the owner's review. SPEC §13 Q-bar-gap-missing. Frame captures,
tables and screenshots before (97c0cda) and after at 1024, 1280, 1440 and 1920 × 950 px (the owner's window):
`<reports_dir>/design_pass_2026-11-30/bar_gap_missing/report.html`.

## 1. The bar's gap above the dock

Measured on the build 97c0cda served: 16 px between the bar and the open dock's border at every window size from
1024 to 2560 px wide and at zoom 90 %, 100 %, 110 % and 125 % (CSS px; 20 screen px at 125 %). The owner's screen is
1920 × 1080 at 100 % Windows scaling, Chrome maximized at 100 % zoom (no zoom saved for 127.0.0.1), so about
1920 × 950: 16 px there too. No hover-label space is reserved any more. Two things can make it look larger: a tab
opened before the panel restarted keeps the previous build's code (38 px) until it is reloaded, and the dock's icons
start 15 px inside its faint border, so the bar's edge to the icons is 31 px. Now: `BAR_GAP` 8, so 8 px above the
border (23 px to the icons) at every size and zoom; minimizing and opening the dock still move the bar on the dock's
spring. Settings uses the same bar.

## 2. The missing-fields message

When it showed: Add account (or Save) clicked right after a change, before the live check (250 ms after typing) had
marked the fields; the server refused and "Fix the marked fields first" appeared at once above the form. Once the check
had marked them, Add account was disabled and a click did nothing.

Now:
- The message names the fields by their on-screen names, in the form's order: "Fill in 2 fields: Firm, Start balance"
  for empty ones, "Fix 1 field: Webhook variable" for wrong values, both joined when both ("Fill in 2 fields: …; fix 1
  field: …"). Each name is a link: a click scrolls the field into view (smoothly; only when it isn't already clear of the
  top and of the save bar) and focuses it. Under it, each field's fix in plain words (the messages from
  `accounts/messages.py`). The named fields get a red outline, which goes when the field is fixed.
- A click on Add account while fields need fixing shows the message and focuses the first field. The button keeps its
  dimmed look while the bar says "N fields to fix" (aria-disabled, no longer disabled), so the click always answers.
  Settings keeps a disabled Save (it has no such message).
- The message unfolds and folds like the banners: its space glides open (`AutoHeight`, 250 ms ease-out) while it fades
  in (220 ms), and it fades out (160 ms) before its space glides shut; it closes by itself once nothing needs fixing,
  and on Undo changes or Discard. Calm: at once.
- The Webhook variable can stay empty (it is needed only for trading, from step 21), so an empty one isn't listed.

## 3. The pass-rate ring's label (owner 2026-12-01)

Monte Carlo's pass-rate ring says "OF EVALS" under the percentage (was "OF EVALUATIONS": 99 px of letters in the ring's
110 px opening, 5 px from the ring at the sides and 1.3 px at its corners). Same style (11 px mono, uppercase,
0.05em tracking); the tracking is repeated on the label's left, since letter-spacing also follows the last letter and
left the letters about 0.3 px left of centre. Measured on the letters themselves (`<reports_dir>/design_pass_2026-11-30/ring_label/`):
at 1024, 1280 and 1440 px the percentage and the label each sit 26–27 px from the ring on both sides, within 0.5 px of
centre, the label's corners 20 px inside the ring. The account rings ("PASS FIRST", "PAYOUT FIRST") get the same centring.
