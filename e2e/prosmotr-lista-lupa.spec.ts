import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// Владелец TG 7096 (отменяет TG 6725 «клик по фото не закрывает»): в полноэкранном просмотре исходного листа ПРОСТОЙ щелчок мышью / касание без сдвига ЗАКРЫВАЕТ;
// ведение мыши — лупа (не закрывает), перетаскивание, колесо, щипок, двойное касание — не закрывают, а двигают/приближают. Крестик и Esc — как были.
// Оба просмотра берём из страницы как есть: сотня и проба `zoomOpen('sheet')` (с лупой), старый просмотр пробы `trSrcZoom`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const i = html.indexOf("<!-- ЛИСТАЛКА СОТНИ BEGIN"), j = html.indexOf("<!-- ЛИСТАЛКА СОТНИ END -->");
const a = html.indexOf("function trSrcZoom(){"), b = html.indexOf("// подпись под листом", a);
const IMG = "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1200"><rect width="1600" height="1200" fill="#d8c9b5"/><path d="M100 100h1400v1000H100z" fill="none" stroke="#333" stroke-width="8"/></svg>');

const page0 = `<!doctype html><meta charset=utf-8><body style="margin:0">
<div id="screen-plan"><div class="panel"><div id="flatRooms"><svg viewBox="0 0 100 60" width="100%"><rect x="5" y="5" width="90" height="50" fill="#eee" stroke="#333"/></svg></div></div></div>
<script>window.LANG='ru'; window.TRIAL=function(){return true}; window.TRO={on:false}; window.flatPlan=function(){}; window.TR_SRC={url:${JSON.stringify(IMG)}}; window.TR_EN=function(){return false};</script>
${html.slice(i, j)}
<script>${html.slice(a, b)}
window.__sotnya=function(){ window.__pgPanel(${JSON.stringify(IMG)},true,''); };
window.__proba=trSrcZoom;</script></body>`;

async function otkryt(page: Page, kak: "sotnya" | "proba") {
  await page.setContent(page0);
  if (kak === "sotnya") {
    await page.evaluate(() => (window as any).__sotnya());
    await page.waitForFunction(() => { const im = document.getElementById("pgImg") as HTMLImageElement | null; return !!im && im.naturalWidth > 0; });
    await page.evaluate(() => document.getElementById("pgTwo")!.setAttribute("data-v", "src"));
    await page.click("#pgImg");
    await page.waitForSelector("#pgZoom");
  } else {
    await page.evaluate(() => (window as any).__proba());
    await page.waitForSelector('#trSrcZoom [data-z="img"]');
    await page.waitForFunction(() => (document.querySelector('#trSrcZoom [data-z="img"]') as HTMLImageElement).naturalWidth > 0);
  }
}
const sel = (kak: string) => (kak === "sotnya" ? "#pgZoom" : "#trSrcZoom");
const foto = (kak: string) => (kak === "sotnya" ? "#pgZoom > svg" : '#trSrcZoom [data-z="img"]');
const otkryto = (page: Page, kak: string) => page.evaluate((s) => !!document.querySelector(s), sel(kak));
// масштаб листа: сотня/проба — viewBox, старый просмотр — ширина картинки
const masshtab = (page: Page, kak: string) => page.evaluate((k) => k === "sotnya" ? document.querySelector("#pgZoom > svg")!.getAttribute("viewBox") : (document.querySelector('#trSrcZoom [data-z="img"]') as HTMLElement).style.width || "1", kak);

// палец: касание/сдвиг через протокол (у `touchscreen` в Playwright только tap)
async function palec(page: Page, tochki: Array<[number, number]>) {
  const cdp = await page.context().newCDPSession(page);
  const p0 = tochki[0];
  if (!p0) throw new Error("палец: нужна хотя бы одна точка");
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: p0[0], y: p0[1] }] });
  for (const p of tochki.slice(1)) await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: p[0], y: p[1] }] });
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
}

for (const kak of ["sotnya", "proba"] as const) {
  test.describe(`просмотр исходного листа (${kak}): щелчок закрывает, движение — нет`, () => {
    test("мышь: ведение, колесо и перетаскивание не закрывают; простой щелчок закрывает", async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 800 });
      await otkryt(page, kak);
      const r = (await page.locator(foto(kak)).boundingBox())!;
      const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
      await page.mouse.move(cx - 30, cy - 30); await page.mouse.move(cx, cy); await page.mouse.move(cx + 20, cy + 10);
      if (kak === "sotnya") expect(await page.evaluate(() => getComputedStyle(document.querySelector("#pgZoom .pgZL")!).display)).toBe("block");   // лупа под курсором
      await page.mouse.wheel(0, kak === "sotnya" ? -400 : 0); await page.waitForTimeout(150);
      await page.mouse.down(); await page.mouse.move(cx + 40, cy + 40, { steps: 4 }); await page.mouse.up();   // протащили — не щелчок
      await page.waitForTimeout(250);
      expect(await otkryto(page, kak)).toBe(true);
      await page.mouse.click(cx, cy);
      expect(await otkryto(page, kak)).toBe(false);
    });

    test("крестик и Esc закрывают", async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 800 });
      await otkryt(page, kak);
      await page.click(kak === "sotnya" ? "#pgZoom .pgZB button" : '#trSrcZoom [data-z="x"]');
      expect(await otkryto(page, kak)).toBe(false);
      await otkryt(page, kak);
      await page.keyboard.press("Escape");
      expect(await otkryto(page, kak)).toBe(false);
    });

    test("телефон 375×667: ведение пальцем не закрывает, двойное касание приближает, одно касание закрывает", async ({ browser }) => {
      const ctx = await browser.newContext({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });
      const page = await ctx.newPage();
      await otkryt(page, kak);
      const r = (await page.locator(foto(kak)).boundingBox())!;
      const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
      await palec(page, [[cx, cy], [cx + 12, cy + 4], [cx + 30, cy + 10], [cx + 50, cy + 16]]);   // ведение пальцем
      await page.waitForTimeout(500);
      expect(await otkryto(page, kak)).toBe(true);
      const pered = await masshtab(page, kak);
      await page.touchscreen.tap(cx, cy); await page.waitForTimeout(80); await page.touchscreen.tap(cx, cy);   // двойное касание
      await page.waitForTimeout(600);
      expect(await otkryto(page, kak)).toBe(true);
      expect(await masshtab(page, kak)).not.toBe(pered);
      await page.touchscreen.tap(cx + 4, cy + 4);   // одно касание без сдвига
      await page.waitForTimeout(600);
      expect(await otkryto(page, kak)).toBe(false);
      await ctx.close();
    });
  });
}

test("старый просмотр пробы: нажали на фото, отпустили на фоне после протаскивания — не закрывается", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await otkryt(page, "proba");
  const im = (await page.locator(foto("proba")).boundingBox())!;
  await page.mouse.move(im.x + im.width / 2, im.y + im.height / 2); await page.mouse.down();
  await page.mouse.move(6, 400); await page.mouse.up(); await page.waitForTimeout(150);
  expect(await otkryto(page, "proba")).toBe(true);
});

test("старый просмотр пробы: щелчок по фону мимо фото закрывает", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await otkryt(page, "proba");
  await page.mouse.click(6, 400);   // слева: поля по бокам вписанного листа 4:3 — фон
  expect(await otkryto(page, "proba")).toBe(false);
});
