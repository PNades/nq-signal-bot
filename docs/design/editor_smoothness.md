# Account editor smoothness (owner 2026-11-30)

Built 2026-11-30 on the synthetic panel, waiting for the owner's review. SPEC §13 Q-editor-smoothness. Frame captures,
tables and screenshots before (7e94bb5) and after at 1024, 1280 and 1440 px:
`<reports_dir>/design_pass_2026-11-30/editor_smoothness/report.html`.

## 1. The Live summary's yellow note

"The last numbers that parsed: fix the marked fields to update them." unfolds and folds like a banner: it sits in an
`AutoHeight` (250 ms, ease-out) and fades in (220 ms) while its space glides open; going, it fades out (160 ms) first,
then its space glides shut. The numbers below glide (≈ 15 frames, at most 6-16 px a frame) instead of jumping 28-48 px
in one frame, and their dimming (to 45 %) fades with the note instead of switching. `AutoHeight` gets `footerFade` (off
here: the page footer doesn't dim for a small fold inside a card). Calm: at once.

## 2. The bar's states

Between "1 field to fix before saving" and "1 unsaved change" (and the draft and saving states) the icon, its colour
and the label crossfade (200 ms); the bar's width glides (250 ms, ease-out) and the note and buttons glide to their new
places on the same clock (Web Animations both, started in the same frame), so the Add account button stays 6.7 px from
the bar's edge in every frame; Add account and Undo changes fade between their enabled and disabled looks (200 ms).
Before: the label, icon and button look switched in one frame and the buttons moved 23 px in one frame. Calm: at once.

## 3. The bar's place

16 px above the open dock's border, the same air the dock has below it (it was 38 px, clear of the dock's hover labels;
the labels now draw over the bar). When the dock is minimized or opened, the bar glides on the dock's own spring
(420 / 36) and settles with it; the entrance and exit keep their slide. The same on Settings (the same bar).

## 4. Form errors

`src/nqbot/accounts/messages.py` turns every validation error into a plain message that names the field as the panel
shows it and says how to fix it: "Webhook variable: enter a name like TP_WEBHOOK_MFFUR1, not the URL", "Firm: enter the
firm's name, e.g. MyFundedFutures", "Start balance: enter a dollar amount above $0", "Payout share of profit: enter a
percentage above 0 and up to 100 (e.g. 30 for 30 %), or leave it blank", "Scaling plan, tier 2, Max minis: enter a
whole number of 0 or more", "Locks when: pick The floor gets there, First payout or Whichever first". Numbers say their
unit and range from the model's own bounds; optional fields add "or leave it blank"; choices list the form's option
names; a value that looks like a URL or key names its field. The derived checks name their field and the fix too
("Risk per trade: lower it to $333.33 or less (the drawdown ÷ 3)"). The error list above the form shows the message
alone (it printed the raw key first). Checked: every field (and the scaling tiers, the after-first-payout group and the
payouts) with null, empty, text, negative, zero, fractions, huge numbers, a bad date, a boolean, a list, an object and
a URL: no pydantic text left (`tests/test_account_messages.py`); the labels follow `fields.ts` (a test keeps them in
step).
