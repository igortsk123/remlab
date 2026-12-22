import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// ВЗГЛЯД ПАЛЬЦЕМ В 3D (владелец TG 4449/4450): «как в панорамах — палец тащит картинку: свайп вниз → взгляд вверх; на любых ссылках так было».
// Здесь — две страницы, которые есть в CI без прода: `/flat` (общий движок, `Scene3D`) и просмотрщик «Пройтись в 3D» (Planwalk, своя сборка).
// Туры на общем шаблоне (/demo, /try, try-pokaz, сотня, встройки, туры застройщика) — на настоящих страницах: `e2e/live/tur-svajp.live.ts`
// (в CI прода нет) + `tests/unit/look-kasanie-znak.test.ts` (все вызовы `.look(` несут тип указателя). Общая настройка — `lib/viewer3d/look-input.ts`.
// Палец — настоящий (протокол браузера), у `touchscreen` в Playwright только tap. Мышь проверяем там, где она есть (/flat): ПК не менялся.
//
// УСТОЙЧИВОСТЬ (22.12, CI красный на 970f91f5: «mouse.move: Test timeout of 120000ms», затем «Target page closed»): в CI сцену рисует
// ПРОГРАММНЫЙ рендер — около 3 кадров в секунду (замер: 8 кадров за 3 с, холст 1264×416), и КАЖДОЕ событие ввода ждёт кадра ≈ 1–1,5 с.
// Прежний тест слал около 70 событий (по 10 stepов у пальца и у мыши) и ждал по таймерам, ≈ 96 с даже на быстрой машине при лимите 120 с —
// на медленном раннере не помещался. Теперь: событий около 22 (достаточно двух stepов — наклон считается по смещению, не по числу stepов:
// замер 100 px = 18° и при 2, и при 10 stepах), а готовность сцены и «событие дошло» ждём по кадрам страницы (`kadry`), а не по часам.
// Размер окна НЕ уменьшать: при 800×600 тот же жест не сдвигал взгляд, при 640×480 сцена не расставлялась.

test.describe.configure({ mode: "serial", timeout: process.env.CI ? 180_000 : 60_000 });

/** Подождать n кадров страницы (requestAnimationFrame внутри страницы): готовность и «событие обработано» — по кадрам, а не по часам. */
async function kadry(page: Page, n = 2) {
  await page.evaluate((count) => new Promise<void>((ok) => {
    const step = (left: number): void => { if (left <= 0) ok(); else requestAnimationFrame(() => step(left - 1)); };
    step(count);
  }), n);
}

async function palec(page: Page, from: [number, number], to: [number, number], steps = 2) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: from[0], y: from[1] }] });
  for (let i = 1; i <= steps; i++) {
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: from[0] + ((to[0] - from[0]) * i) / steps, y: from[1] + ((to[1] - from[1]) * i) / steps }] });
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await cdp.detach();
  await kadry(page, 1);
}

/** Мышью: нажать в `from`, протащить в `to` (два stepа — как у пальца), отпустить. */
async function mysh(page: Page, from: [number, number], to: [number, number], steps = 2) {
  await page.mouse.move(from[0], from[1]);
  await page.mouse.down();
  await page.mouse.move(to[0], to[1], { steps });
  await page.mouse.up();
  await kadry(page, 1);
}

test.describe("/flat: общий движок (Scene3D)", () => {
  test.use({ viewport: { width: 1280, height: 800 }, hasTouch: true });
  type Viewer = { viewPose(): { yaw: number; pitch: number }; debugState(): { placed: number } };
  const poza = (page: Page) => page.evaluate(() => (window as unknown as { __flatViewer: Viewer }).__flatViewer.viewPose());

  test("палец вниз — взгляд вверх; палец вверх — вниз; мышь вниз — взгляд вниз, как было", async ({ page }) => {
    test.setTimeout(process.env.CI ? 180_000 : 120_000);
    await page.goto("/flat");
    await page.getByRole("tab", { name: "Бродилка" }).click();
    await page.waitForFunction(() => ((window as unknown as { __flatViewer?: Viewer }).__flatViewer?.debugState().placed ?? 0) >= 15, null, { timeout: 60_000 });
    await kadry(page, 3);
    const cv = (await page.locator("canvas").first().boundingBox())!;
    const x = cv.x + cv.width * 0.5, y0 = cv.y + cv.height * 0.3, dy = 100;

    const p0 = await poza(page);
    await palec(page, [x, y0], [x, y0 + dy]);
    const p1 = await poza(page);
    expect(p1.pitch - p0.pitch, `палец вниз: наклон ${p0.pitch} → ${p1.pitch} (должен расти — взгляд вверх)`).toBeGreaterThan(3);

    await palec(page, [x, y0 + dy], [x, y0]);
    const p2 = await poza(page);
    expect(p2.pitch - p1.pitch, `палец вверх: наклон ${p1.pitch} → ${p2.pitch} (должен падать)`).toBeLessThan(-3);

    // горизонталь не менялась: палец вправо → поворот налево (картинка едет за пальцем), знак угла у движка — как у мыши
    const h0 = await poza(page);
    await palec(page, [x - 60, y0], [x + 60, y0]);
    const h1 = await poza(page);
    await mysh(page, [x - 60, y0], [x + 60, y0]);
    const h2 = await poza(page);
    expect(Math.sign(h1.yaw - h0.yaw), "горизонталь: палец и мышь поворачивают в одну сторону (не менялось)").toBe(Math.sign(h2.yaw - h1.yaw));
    expect(Math.abs(h1.yaw - h0.yaw)).toBeGreaterThan(5);

    // мышь вниз — как было: взгляд вниз
    const m0 = await poza(page);
    await mysh(page, [x, y0], [x, y0 + dy]);
    const m1 = await poza(page);
    expect(m1.pitch - m0.pitch, `мышь вниз: наклон ${m0.pitch} → ${m1.pitch} (ПК не менялся: падает)`).toBeLessThan(-3);
  });
});

test.describe("Planwalk «Пройтись в 3D»: правая половина экрана ведёт взгляд", () => {
  test.use({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });
  type PW = { load(plan: unknown, src: string): unknown; setMode(m: string): void; state(): { mode: string; camera: { yaw: number; pitch: number } } };
  const plan = JSON.parse(readFileSync("tests/fixtures/trial-plan-clean.json", "utf8")) as unknown;
  const kamera = (page: Page) => page.evaluate(() => (window as unknown as { planwalk: PW }).planwalk.state().camera);

  /** Разность углов в градусах, приведённая к (−180; 180] — камера может перейти через ±180°. */
  const angleDiff = (a: number, b: number) => { let d = (a - b) % 360; if (d > 180) d -= 360; if (d <= -180) d += 360; return d; };

  test("палец вниз по правой половине — взгляд вверх; вверх — вниз; вправо — налево, влево — направо", async ({ page }) => {
    await page.goto("/vendor/planwalk/planwalk.html?issues=0");
    await page.waitForFunction(() => typeof (window as unknown as { planwalk?: PW }).planwalk?.load === "function");
    await page.evaluate((p) => { const w = (window as unknown as { planwalk: PW }).planwalk; w.load(p, "paste"); w.setMode("walk"); }, plan);
    await page.waitForFunction(() => (window as unknown as { planwalk: PW }).planwalk.state().mode === "walk");
    await kadry(page, 3);

    const k0 = await kamera(page);
    await palec(page, [280, 250], [280, 360]);
    const k1 = await kamera(page);
    expect(k1.pitch - k0.pitch, `палец вниз: наклон ${k0.pitch} → ${k1.pitch} (должен расти — взгляд вверх)`).toBeGreaterThan(3);
    await palec(page, [280, 360], [280, 250]);
    const k2 = await kamera(page);
    expect(k2.pitch - k1.pitch, `палец вверх: наклон ${k1.pitch} → ${k2.pitch} (должен падать)`).toBeLessThan(-3);

    // горизонталь (22.12, ❓26): палец вправо — картинка едет вправо, то есть взгляд поворачивается НАЛЕВО (угол падает); влево — обратно
    const y0 = (await kamera(page)).yaw;
    await palec(page, [240, 300], [340, 300]);
    const y1 = (await kamera(page)).yaw;
    expect(angleDiff(y1, y0), `палец вправо: угол ${y0} → ${y1} (должен падать — картинка за пальцем)`).toBeLessThan(-3);
    await palec(page, [340, 300], [240, 300]);
    const y2 = (await kamera(page)).yaw;
    expect(angleDiff(y2, y1), `палец влево: угол ${y1} → ${y2} (должен расти)`).toBeGreaterThan(3);
  });
});
