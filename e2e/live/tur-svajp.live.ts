import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { devices, expect, test, type BrowserContextOptions, type Frame, type Page } from "@playwright/test";

import { LIVE_CHECK_HEADERS } from "./browser";

// ВЗГЛЯД ПАЛЬЦЕМ В 3D-ТУРЕ НА НАСТОЯЩИХ СТРАНИЦАХ (владелец TG 4449/4450: «как в панорамах — палец тащит картинку: свайп вниз → взгляд вверх;
// на любых ссылках так было»). Страницы — с прода, касание — настоящее (протокол браузера `Input.dispatchTouchEvent`), состояние — из самой сцены.
// Общая настройка — `lib/viewer3d/look-input.ts`; те же проверки без браузера и прода — `tests/unit/look-kasanie-znak.test.ts`.
//
//   Адреса:    LIVE_TUR_URLS='/demo/|/test/try-pokaz/?ru=&lang=ru|<сотня>|<тур /try>|<тур застройщика>'  (разделитель «|»; по умолчанию — первые два).
//              Шаблон у всех один (`tools/scout/flat215-demo/index.html`): тур открывается во вкладке «3D вид» (`vwMode('walk')`), в рамке или без.
//   ПОСЛЕ ВЫКЛАДКИ (прод как есть): `pnpm exec playwright test -c playwright.live.config.ts tur-svajp` — красное, пока страница не обновлена.
//   ДО ВЫКЛАДКИ (правка только в копии): `LIVE_LOOK_LOCAL=1` — в HTML страницы подменяются три вызова `.look(` (добавляется `e.pointerType`),
//              а движок `lib/scene.<версия>.js` отдаётся свежесобранный из этой копии (`tools/flat3d/build-scene-bundle.mjs`); данные, каталог, картинки — прода.
//   Кадры:     LIVE_SHOTS_DIR=<папка> — кадр «в начале» и «после свайпа вниз» на каждой странице (телефон 375×667).

const say = (...a: unknown[]) => console.log("  ·", ...a);
const URLS = (process.env.LIVE_TUR_URLS || "/demo/?live=force&quiz=0|/test/try-pokaz/?ru=&lang=ru").split("|").map((s) => s.trim()).filter(Boolean);
const LOCAL = process.env.LIVE_LOOK_LOCAL === "1";
const SHOTS = process.env.LIVE_SHOTS_DIR || "";
// Профиль устройства (Z183, цели №5): LIVE_DEVICE="Pixel 7" — Android (Chromium, настоящее касание по CDP); LIVE_DEVICE="iPhone 13" + LIVE_WEBKIT=1 — iPhone (WebKit).
// Размер окна остаётся 375×667. В WebKit нет CDP: палец — события указателя `pointerType: "touch"`, посланные в рамку тура (`palecSint`), то есть проверяется движок и код
// страницы в Safari, а не аппаратное касание.
const DEVICE = process.env.LIVE_DEVICE || "";
const profil = (): BrowserContextOptions => {
  if (!DEVICE) return {};
  const d = devices[DEVICE];
  if (!d) throw new Error("нет профиля устройства: " + DEVICE);
  const { defaultBrowserType: _t, ...ostalnoe } = d;
  return ostalnoe;
};
// Прогон по СТЕНДУ (Z183, цели №5): LIVE_BASE_URL=https://<адрес стенда>, LIVE_STEND_KUKA_FILE=<файл 600 с одним значением куки `rt_k` личной ссылки; значение не печатается>;
// самоподписанный УЦ стенда — ignoreHTTPSErrors только при этой переменной; браузер в другой сети — LIVE_PROXY=socks5://127.0.0.1:<порт> (см. playwright.live.config.ts).
const STEND_FILE = process.env.LIVE_STEND_KUKA_FILE || "";
const phone: BrowserContextOptions = { ...profil(), viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2, locale: "ru-RU" };

// три места вызова `.look(` у страницы, как на проде (до правки) → как в копии (после): тип указателя — третьим аргументом
const PAIRS: [string, string, boolean][] = [
  // на боевой странице код сжат (`;` → `,`), поэтому ищем без знака в конце
  ["LIVE.scene.look(e.clientX-last.x,e.clientY-last.y)", "LIVE.scene.look(e.clientX-last.x,e.clientY-last.y,e.pointerType)", true],
  ["sc.look(dx,dy)", "sc.look(dx,dy,e.pointerType)", false],
];

let bundleJs = "";
test.beforeAll(() => {
  if (!LOCAL) return;
  const out = mkdtempSync(join(tmpdir(), "tur-svajp-"));
  execFileSync("node", ["tools/flat3d/build-scene-bundle.mjs", "--out", out], { stdio: "pipe" });
  const m = JSON.parse(readFileSync(join(out, "scene.json"), "utf8")) as { file: string };
  bundleJs = readFileSync(join(out, m.file), "utf8");
  say("ЛОКАЛЬНЫЙ ДВИЖОК:", m.file, Math.round(bundleJs.length / 1024), "КБ");
});

async function otkryt(browser: import("@playwright/test").Browser, url: string): Promise<{ page: Page; tour: Frame; close: () => Promise<void>; patched: () => number }> {
  const ctx = await browser.newContext({ ...phone, extraHTTPHeaders: LIVE_CHECK_HEADERS, ...(STEND_FILE ? { ignoreHTTPSErrors: true } : {}) });
  if (STEND_FILE) await ctx.addCookies([{ name: "rt_k", value: readFileSync(STEND_FILE, "utf8").trim(), url: new URL(process.env.LIVE_BASE_URL ?? "").origin + "/", httpOnly: true, secure: true, sameSite: "Lax" }]);
  const page = await ctx.newPage();
  // WebKit: события пальца шлёт `palecSint` не от настоящего указателя — захват указателя страницей (`setPointerCapture`) на таком id падает; в движке он для жеста не нужен
  if (browser.browserType().name() !== "chromium") await page.addInitScript(() => { Element.prototype.setPointerCapture = () => {}; Element.prototype.releasePointerCapture = () => {}; });
  let patched = 0;
  await page.route(/\/api\/events/, (r) => r.fulfill({ status: 204, body: "" }));
  if (LOCAL) {
    await page.route(/\/lib\/scene\.[0-9a-z]+\.js(\?.*)?$/, (r) => r.fulfill({ status: 200, contentType: "application/javascript", body: bundleJs }));
    await page.route((u) => !/\.(js|mjs|css|png|jpe?g|webp|svg|json|woff2?|glb|gltf|mp4)$/i.test(u.pathname), async (r) => {
      if (r.request().resourceType() !== "document") return r.continue();
      const res = await r.fetch();
      let body = await res.text();
      if (body.includes("LIVE.scene.look(")) {
        for (const [a, b, must] of PAIRS) {
          if (body.includes(a)) { body = body.split(a).join(b); patched++; } else if (must) throw new Error(`подмена не применилась: нет «${a}»`);
        }
      }
      await r.fulfill({ response: res, body });
    });
  }
  await page.goto(url, { waitUntil: "domcontentloaded" });
  // рамка тура — та, где есть сцена демо (`LIVE`, `vwMode`): сама страница или рамка внутри оболочки показа
  let tour: Frame | null = null;
  for (let i = 0; i < 120 && !tour; i++) {
    for (const f of page.frames()) {
      const ok = await f.evaluate("typeof LIVE!=='undefined'&&typeof vwMode==='function'&&typeof D!=='undefined'&&!!D").catch(() => false);
      if (ok) { tour = f; break; }
    }
    if (!tour) await page.waitForTimeout(500);
  }
  if (!tour) throw new Error("на странице нет тура (LIVE/vwMode) за 60 с: " + url);
  // страница показа (оболочка с рамкой): сверху её вкладки «Фото | Интерьер | Планировка | 3D вид»; пока выбрано «Фото», касания ловит фото,
  // а не сцена — человек нажимает «Интерьер» (3D комнаты, взгляд пальцем); «3D вид» там — кукла сверху, не взгляд
  if (tour !== page.mainFrame()) await page.getByText("Интерьер", { exact: true }).first().click();
  // «3D вид»: окно комнаты открыто (на /demo его открывает человек), режим «3D», сцена поднята; без окна `liveShow` уходит вхолостую —
  // повторяем каждые 10 с, пока сцена не станет готовой (живые тесты /demo: `e2e/live/demo-map-rest.live.ts` openWalk)
  const TOUR_3D = "(()=>{const sh=document.getElementById('shot'); if(sh&&!sh.classList.contains('on')&&typeof openLiveWindow==='function'){try{openLiveWindow();}catch(e){}} if(VW.mode!=='walk')vwMode('walk'); try{liveShow();}catch(e){}})()";
  for (let i = 0; i < 12 && !(await tour.evaluate("!!LIVE.scene && LIVE.state === 'ready'").catch(() => false)); i++) {
    await tour.evaluate(TOUR_3D).catch(() => {});
    await page.waitForTimeout(10_000);
  }
  await tour.waitForFunction("!!LIVE.scene && LIVE.state === 'ready'", null, { timeout: 30_000, polling: 250 });
  await page.waitForTimeout(2500);   // подлёт камеры к кадру закончился
  return { page, tour, close: () => ctx.close(), patched: () => patched };
}

/** Холст сцены в координатах окна страницы (рамка внутри оболочки — со сдвигом рамки) и точка под ним (не кнопка, не карточка). */
async function polotno(page: Page, tour: Frame) {
  const r = (await tour.evaluate("(()=>{const r=LIVE.canvas.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}})()")) as { x: number; y: number; w: number; h: number };
  let ox = 0, oy = 0;
  if (tour !== page.mainFrame()) { const b = await (await tour.frameElement()).boundingBox(); ox = b?.x ?? 0; oy = b?.y ?? 0; }
  // верхняя полоса вкладок и нижняя шторка перекрывают холст: ищем столбец и отрезок, где под пальцем именно холст
  for (const fx of [0.5, 0.42, 0.58, 0.35, 0.65]) for (const fy0 of [0.22, 0.18, 0.28, 0.14]) {
    const x = r.x + fx * r.w, y0 = r.y + fy0 * r.h, y1 = y0 + 110;
    const ok = (await tour.evaluate(`(()=>{const a=document.elementFromPoint(${x},${y0}), b=document.elementFromPoint(${x},${y1}), c=document.elementFromPoint(${x},${(y0 + y1) / 2});return a===LIVE.canvas&&b===LIVE.canvas&&c===LIVE.canvas})()`)) as boolean;
    if (ok) return { x: ox + x, y: oy + y0, h: 110, cx: ox + r.x + 0.5 * r.w, cy: oy + r.y + 0.35 * r.h, w: r.w, ox, oy };
  }
  throw new Error("не нашёл на холсте отрезок без кнопок под пальцем");
}

/** Палец: касание → движение шагами → отпускание (у `touchscreen` в Playwright только tap). */
/** Не Chromium (WebKit): рамка тура и сдвиг рамки в окне — палец идёт событиями указателя внутри рамки. */
let SINT: { tour: Frame; ox: number; oy: number } | null = null;

/** Палец без CDP: pointerdown → pointermove шагами → pointerup на холсте сцены, `pointerType: "touch"`; координаты окна страницы переводятся в координаты рамки. */
async function palecSint(page: Page, s: { tour: Frame; ox: number; oy: number }, from: [number, number], to: [number, number], steps: number) {
  await s.tour.evaluate(({ f, t, n }: { f: [number, number]; t: [number, number]; n: number }) => new Promise<void>((ok) => {
    // LIVE — `const` страницы тура (глобальная лексическая область, не свойство window): по имени, через eval
    const cv = eval("LIVE.canvas") as HTMLElement;
    const ev = (type: string, x: number, y: number) => new PointerEvent(type, { pointerId: 7, pointerType: "touch", isPrimary: true, clientX: x, clientY: y, bubbles: true, cancelable: true, button: 0, buttons: type === "pointerup" ? 0 : 1 });
    cv.dispatchEvent(ev("pointerdown", f[0], f[1]));
    let i = 0;
    const step = (): void => {
      i++;
      cv.dispatchEvent(ev("pointermove", f[0] + ((t[0] - f[0]) * i) / n, f[1] + ((t[1] - f[1]) * i) / n));
      if (i < n) requestAnimationFrame(step); else { cv.dispatchEvent(ev("pointerup", t[0], t[1])); ok(); }
    };
    requestAnimationFrame(step);
  }), { f: [from[0] - s.ox, from[1] - s.oy] as [number, number], t: [to[0] - s.ox, to[1] - s.oy] as [number, number], n: steps });
  await page.waitForTimeout(400);
}

async function palec(page: Page, from: [number, number], to: [number, number], steps = 10) {
  if (SINT) return palecSint(page, SINT, from, to, steps);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: from[0], y: from[1] }] });
  for (let i = 1; i <= steps; i++) {
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: from[0] + ((to[0] - from[0]) * i) / steps, y: from[1] + ((to[1] - from[1]) * i) / steps }] });
    await page.waitForTimeout(16);
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await cdp.detach();
  await page.waitForTimeout(400);
}

async function mysh(page: Page, from: [number, number], to: [number, number], steps = 10) {
  await page.mouse.move(from[0], from[1]);
  await page.mouse.down();
  for (let i = 1; i <= steps; i++) await page.mouse.move(from[0] + ((to[0] - from[0]) * i) / steps, from[1] + ((to[1] - from[1]) * i) / steps);
  await page.mouse.up();
  await page.waitForTimeout(400);
}

const poza = async (tour: Frame) => (await tour.evaluate("LIVE.scene.pose()")) as { yaw: number; pitch: number };
/** Где на экране предметы: средняя точка видимых меток (по номерам) — «картинка поехала» видно независимо от знаков углов. */
const metki = async (tour: Frame) =>
  (await tour.evaluate("LIVE.scene.pins().filter(p=>p.visible).map(p=>({i:p.index,x:p.x,y:p.y}))")) as { i: number; x: number; y: number }[];
function sdvig(a: { i: number; x: number; y: number }[], b: { i: number; x: number; y: number }[], k: "x" | "y"): number | null {
  const d = a.map((p) => { const q = b.find((z) => z.i === p.i); return q ? q[k] - p[k] : null; }).filter((v): v is number => v !== null);
  return d.length ? d.reduce((s, v) => s + v, 0) / d.length : null;
}

for (const url of URLS) {
  test.describe(`взгляд пальцем: ${url}`, () => {
    test.describe.configure({ mode: "serial" });
    test("палец вниз — взгляд вверх (картинка за пальцем); горизонталь — за пальцем; мышь — как была", async ({ browser, browserName }) => {
      test.setTimeout(240_000);
      const { page, tour, close, patched } = await otkryt(browser, url);
      try {
        if (LOCAL) { expect(patched(), "в HTML страницы не нашлось вызовов .look(") .toBeGreaterThan(0); say("подменено мест:", patched()); }
        const t = await polotno(page, tour);
        SINT = browserName === "chromium" ? null : { tour, ox: t.ox, oy: t.oy };
        const tag = url.replace(/[^a-z0-9]+/gi, "_").slice(0, 40);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/${tag}-1-nachalo.png` });
        const p0 = await poza(tour), m0 = await metki(tour);

        // 1. палец вниз
        await palec(page, [t.x, t.y], [t.x, t.y + t.h]);
        const p1 = await poza(tour), m1 = await metki(tour);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/${tag}-2-palec-vniz.png` });
        const dP = p1.pitch - p0.pitch, dY = sdvig(m0, m1, "y");
        say(`палец вниз ${t.h}px: наклон ${p0.pitch.toFixed(1)}° → ${p1.pitch.toFixed(1)}° (Δ${dP.toFixed(1)}°), метки по вертикали ${dY === null ? "нет видимых" : dY.toFixed(0) + "px"}`);
        expect.soft(dP, "свайп вниз пальцем должен поднимать взгляд (наклон растёт)").toBeGreaterThan(3);
        if (dY !== null) expect.soft(dY, "предметы на экране едут ВНИЗ за пальцем").toBeGreaterThan(5);

        // 2. палец вверх — обратно
        await palec(page, [t.x, t.y + t.h], [t.x, t.y]);
        const p2 = await poza(tour);
        say(`палец вверх: наклон → ${p2.pitch.toFixed(1)}°`);
        expect.soft(p2.pitch - p1.pitch, "свайп вверх пальцем опускает взгляд").toBeLessThan(-3);

        // 3. горизонталь: палец вправо — предметы едут вправо (картинка за пальцем; не менялась)
        const m3 = await metki(tour);
        await palec(page, [t.cx - 60, t.cy], [t.cx + 60, t.cy]);
        const m4 = await metki(tour), dX = sdvig(m3, m4, "x");
        say(`палец вправо 120px: метки по горизонтали ${dX === null ? "нет видимых" : dX.toFixed(0) + "px"}`);
        if (dX !== null) expect.soft(dX, "горизонталь: предметы едут ВПРАВО за пальцем").toBeGreaterThan(5);

        // 3б. палец влево — зеркально: предметы едут ВЛЕВО за пальцем
        await palec(page, [t.cx + 60, t.cy], [t.cx - 60, t.cy]);
        const m4l = await metki(tour), dXl = sdvig(m4, m4l, "x");
        say(`палец влево 120px: метки по горизонтали ${dXl === null ? "нет видимых" : dXl.toFixed(0) + "px"}`);
        if (dXl !== null) expect.soft(dXl, "горизонталь: предметы едут ВЛЕВО за пальцем").toBeLessThan(-5);

        // 4. мышь вниз — как было (взгляд вниз, предметы едут вверх)
        const p5 = await poza(tour), m5 = await metki(tour);
        await mysh(page, [t.x, t.y], [t.x, t.y + t.h]);
        const p6 = await poza(tour), m6 = await metki(tour), dYm = sdvig(m5, m6, "y");
        say(`мышь вниз: наклон Δ${(p6.pitch - p5.pitch).toFixed(1)}°, метки ${dYm === null ? "нет" : dYm.toFixed(0) + "px"}`);
        expect.soft(p6.pitch - p5.pitch, "мышь вниз — взгляд вниз, как было").toBeLessThan(-3);
      } finally { await close(); }
    });
  });
}
