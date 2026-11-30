// KILL and FLAT ALL over every kind of dialog (pages/shell.md: "Nothing ever covers the top bar's right end; dialogs
// open below it in z-order except the kill confirm"; design pass 2026-11-30, finding 7). Run by
// tests/test_ui_risk_controls_dialogs.py against a scratch synthetic panel; never point it at the owner's panel (its
// FLAT ALL and KILL clicks are real requests: before step 22 they only log, from step 22 they act).
//
// For each width, each dialog (a Radix dialog: Settings › Clear UI settings; the ? shortcut sheet; the Ctrl K palette)
// and each control: open the dialog, check the control's centre hits the control (nothing over it), click it once with
// the mouse, and check the first click acted: FLAT ALL posts /api/actions/flat; KILL opens its confirm, whose KILL
// posts /api/actions/kill. Prints one JSON line per case; exit 1 if any case failed.
//
//   node ui/web/scripts/risk_controls_check.mjs http://127.0.0.1:<port>
import { chromium } from "playwright";

const BASE = process.argv[2];
if (!BASE || !/^http:\/\/127\.0\.0\.1:\d+$/.test(BASE)) { console.error("usage: risk_controls_check.mjs http://127.0.0.1:<port>"); process.exit(2); }
const WIDTHS = [[1024, 768], [1440, 900]];
const DIALOGS = {
  radix: { path: "/settings", open: async (p) => { await p.getByRole("button", { name: "Clear UI settings" }).click(); await p.getByRole("dialog").waitFor(); } },
  sheet: { path: "/accounts", open: async (p) => { await p.keyboard.press("?"); await p.getByRole("dialog").waitFor(); } },
  palette: { path: "/accounts", open: async (p) => { await p.keyboard.press("Control+k"); await p.getByRole("dialog").waitFor(); } },
};
const SEL = { flat: "[data-flat-all]", kill: "[data-risk-controls] button[aria-haspopup=dialog]" };

const browser = await chromium.launch();
let failed = 0;
for (const [w, h] of WIDTHS) {
  for (const [name, d] of Object.entries(DIALOGS)) {
    for (const control of ["flat", "kill"]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, colorScheme: "dark" });
      await ctx.addInitScript(() => { try { sessionStorage.setItem("creamflow.splashShown", "1"); } catch { /* storage blocked */ } });
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      const res = { width: w, dialog: name, control, ok: false };
      try {
        await page.goto(BASE + d.path, { waitUntil: "load" });
        await page.locator(SEL[control]).waitFor();
        await page.waitForTimeout(600);
        await d.open(page);
        await page.waitForTimeout(400);
        const box = await page.locator(SEL[control]).boundingBox();
        const x = box.x + box.width / 2, y = box.y + box.height / 2;
        res.hitsControl = await page.evaluate(({ sel, x, y }) => { const b = document.querySelector(sel); const hit = document.elementFromPoint(x, y); return !!hit && b.contains(hit); }, { sel: SEL[control], x, y });
        if (control === "flat") {
          const posted = page.waitForResponse((r) => r.url().endsWith("/api/actions/flat") && r.request().method() === "POST", { timeout: 4000 });
          await page.mouse.click(x, y);
          res.status = (await posted).status();
          res.ok = res.hitsControl && res.status === 200;
        } else {
          await page.mouse.click(x, y);
          await page.locator("[data-confirm-dialog]").waitFor({ timeout: 3000 });
          res.confirmOpen = true;
          const posted = page.waitForResponse((r) => r.url().endsWith("/api/actions/kill") && r.request().method() === "POST", { timeout: 4000 });
          await page.locator("[data-confirm-dialog] [data-confirm]").click();
          res.status = (await posted).status();
          res.ok = res.hitsControl && res.status === 200;
        }
      } catch (e) {
        res.error = String(e.message ?? e).split("\n")[0];
      }
      if (errors.length) { res.pageErrors = errors; res.ok = false; }
      if (!res.ok) failed++;
      console.log(JSON.stringify(res));
      await ctx.close();
    }
  }
}
await browser.close();
process.exit(failed ? 1 : 0);
