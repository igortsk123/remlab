import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Владелец TG 7046/7060 (Z56): в правке плана щелчок по подписи площади «~10,3 м² ✎» выбирал окно под ней (205 см), а не открывал правку площади.
// Правило: подпись площади (число, ✎, её зона нажатия) приоритетнее окна, двери и стены под ней — даже если сверху лежат ручки выбранного проёма.
// Берём `areaAt` из страницы как есть и ставим под настоящую раскладку: окно (линия), поверх — наложение правки с ручкой, подпись и её зона.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("function areaAt(svg,e){"), b = html.indexOf("function areaBind(svg){", a);
const gest0 = html.indexOf("let AREA_GEST=null;"), gest1 = html.indexOf("\n}\n", b) + 3;
const HANDLER = html.slice(html.indexOf("svg.addEventListener('pointerdown',e=>{if(e.button>0)return;"));

const page0 = `<!doctype html><meta charset=utf-8><body style="margin:0">
<svg id="s" viewBox="0 0 100 60" width="800" height="480" style="display:block">
  <rect x="5" y="5" width="90" height="50" fill="#eee" stroke="#333"/>
  <line data-win="1" x1="20" y1="30" x2="80" y2="30" stroke="#2F7FC1" stroke-width="2"/>
  <rect data-area="living" data-area-hit="1" x="38" y="25" width="24" height="10" fill="transparent"/>
  <text data-area="living" x="50" y="31" text-anchor="middle" font-size="4">~10,3 м² ✎</text>
  <g data-tr-op-ovl="1"><rect x="46" y="28" width="8" height="4" fill="#5A9BD4" data-tr-op-h="m"/><circle cx="20" cy="30" r="3" fill="#fff" data-tr-op-h="a"/></g>
</svg>
<script>${html.slice(a, b)}
window.__got=[]; document.getElementById('s').addEventListener('pointerdown',e=>{ const t=areaAt(document.getElementById('s'),e); window.__got.push(t?t.getAttribute('data-area'):null); });</script></body>`;

test("подпись площади выигрывает у окна и ручек под/над ней", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 600 });
  await page.setContent(page0);
  const box = (await page.locator("#s").boundingBox())!;
  const at = (x: number, y: number) => ({ x: box.x + (x / 100) * box.width, y: box.y + (y / 60) * box.height });
  const mid = at(50, 30);                       // центр подписи: здесь же окно и ручка «середина» выбранного окна
  await page.mouse.click(mid.x, mid.y);
  const left = at(30, 30);                      // то же окно, но левее подписи и её зоны
  await page.mouse.click(left.x, left.y);
  const handle = at(20, 30);                    // ручка конца окна
  await page.mouse.click(handle.x, handle.y);
  expect(await page.evaluate(() => (window as any).__got)).toEqual(["living", null, null]);
});

test("в правке нажатие на подпись площади не идёт в выбор окна/стены (`troDown`), а щелчок открывает правку площади", () => {
  expect(HANDLER).toMatch(/^svg\.addEventListener\('pointerdown',e=>\{if\(e\.button>0\)return; if\(areaOn\(\)&&!areaYield\(\)&&areaAt\(svg,e\)\)return; e\.preventDefault\(\); troDown\(svg,e\);\}\);/);
  // Z52: пока включена «Стена» (areaYield), подпись площади уступает старту стены; иначе — как было: на подписи нажатие в troDown не идёт
  expect(html).toMatch(/const go=e=>\{if\(areaYield\(\)\)return false; const g=AREA_GEST; AREA_GEST=null;/);
});

// Z64: на телефоне короткая протяжка ручки стены (до ~15 px) браузер считает касанием и шлёт click в конце жеста — он открывал «Название / Площадь» под пальцем.
// Берём `areaBind` из страницы как есть; ручка лежит поверх зоны подписи, как в странице; жест — настоящие касания через CDP (touchStart → touchMove×N → touchEnd).
const page1 = `<!doctype html><meta charset=utf-8><body style="margin:0">
<svg id="s" viewBox="0 0 100 60" width="800" height="480" style="display:block;touch-action:none">
  <rect data-area="living" data-area-hit="1" x="38" y="25" width="24" height="10" fill="transparent"/>
  <text data-area="living" x="50" y="31" text-anchor="middle" font-size="4">~10,3 м² ✎</text>
  <circle id="h" cx="50" cy="30" r="3" fill="#fff" stroke="#333"/>
</svg>
<script>
window.__opened=[]; window.TRO={drag:false};
const areaOn=()=>true, areaYield=()=>false, areaEdit=id=>window.__opened.push(id);
${html.slice(a, gest0)}
${html.slice(gest0, gest1)}
const svg=document.getElementById('s'), h=document.getElementById('h');
h.addEventListener('pointerdown',e=>{TRO.drag=true; svg.setPointerCapture(e.pointerId);});
svg.addEventListener('pointerup',()=>{ if(TRO.drag){ TRO.drag=false; h.remove(); } });
areaBind(svg);
</script></body>`;

test.describe("Z64 · касание телефона", () => {
  test.use({ hasTouch: true, viewport: { width: 900, height: 600 } });
  const gesture = async (page: import("@playwright/test").Page, from: { x: number; y: number }, steps: number, dx: number) => {
    const cdp = await page.context().newCDPSession(page);
    const tp = (type: "touchStart" | "touchMove" | "touchEnd", p?: { x: number; y: number }) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: p ? [{ x: p.x, y: p.y, id: 1 }] : [] });
    await tp("touchStart", from);
    for (let i = 1; i <= steps; i++) await tp("touchMove", { x: from.x + (dx * i) / steps, y: from.y });
    await tp("touchEnd");
    await page.waitForTimeout(400);
  };
  const centre = async (page: import("@playwright/test").Page) => {
    const box = (await page.locator("#s").boundingBox())!;
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };

  test("короткая протяжка ручки поверх подписи не открывает правку площади", async ({ page }) => {
    await page.setContent(page1);
    await gesture(page, await centre(page), 8, 10);   // 10 px — меньше порога касания браузера, click придёт
    expect(await page.evaluate(() => (window as any).__opened)).toEqual([]);
  });

  test("обычное касание подписи (без протяжки) открывает правку площади", async ({ page }) => {
    await page.setContent(page1);
    await page.evaluate(() => document.getElementById("h")!.remove());
    await gesture(page, await centre(page), 0, 0);
    expect(await page.evaluate(() => (window as any).__opened)).toEqual(["living"]);
  });
});
