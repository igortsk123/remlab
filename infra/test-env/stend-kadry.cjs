// Z101 · кадры живой пробы тура на стенде: ПК 1440×900 и телефон 375×667. Порядок шагов (25.12, по кадрам директора):
//   1) /try/<id>/tour?k=… ДО подтверждения — «Ваша планировка: лист | план» с кнопками «Исправить» и «Всё верно, подтвердить» (кадр 1-proverka; страницы /check нет — 404);
//   2) нажать «Всё верно» (на телефоне «✓ Всё верно») — 3D и вкладка «План квартиры» появляются только после подтверждения; дождаться canvas, кадр 2-tur-3d;
//   3) вкладка «План квартиры» — кадр 3-tur-plan2d.
// Запуск (из stend-tur-proba.sh, под remlab-test): node stend-kadry.cjs <id задания> <папка кадров>
// Окружение: STEND_BASE_URL (адрес стенда), STEND_KUKA (кука rt_k), STEND_K (ключ правки задания), G1_NODE_MODULES (node_modules с @playwright/test),
// PLAYWRIGHT_BROWSERS_PATH (как у Г1). Кука и ключ в вывод НЕ идут: печатаются только имена файлов и пути без запроса.
// Сеть — только адрес стенда; платного нет. Нажимается одна кнопка — «Всё верно» заданию самой пробы (3D уже собран: подтверждение закрывается сразу, без пересборки);
// если страница вместо этого просит диалог пересборки («Подтвердить» — очередь воркера), скрипт его НЕ нажимает и честно пишет «НЕ вышло».
"use strict";
const fs = require("node:fs");
const path = require("node:path");

const [ID, OUT] = process.argv.slice(2);
const BASE = process.env.STEND_BASE_URL || "";
const KUKA = process.env.STEND_KUKA || "";
const K = process.env.STEND_K || "";
const NM = process.env.G1_NODE_MODULES || "";
if (!ID || !OUT || !BASE || !KUKA || !K || !NM) { console.error("kadry: нужны <id> <папка> и STEND_BASE_URL, STEND_KUKA, STEND_K, G1_NODE_MODULES"); process.exit(2); }
if (!/^[A-Za-z0-9_-]+$/.test(ID)) { console.error("kadry: странный id"); process.exit(2); }

const { chromium } = require(path.join(NM, "@playwright", "test"));
const origin = new URL(BASE);
const PUT_TURA = `/try/${ID}/tour?lang=ru&k=${K}`;          // и «проверка» (до подтверждения), и тур (после): отдельной страницы /check нет
const PROFILI = [
  { imya: "pk", opts: { viewport: { width: 1440, height: 900 } } },
  { imya: "375", opts: { viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } },
];
const bez = (s) => String(s).split(KUKA).join("***").split(K).join("***").slice(0, 160);

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const br = await chromium.launch({ args: ["--ignore-gpu-blocklist", "--enable-unsafe-swiftshader", "--use-gl=angle", "--use-angle=swiftshader"] });
  let vsego = 0, gotovo = 0;
  for (const pr of PROFILI) {
    const ctx = await br.newContext({ ...pr.opts, ignoreHTTPSErrors: true });   // УЦ стенда браузеру не известен; адрес — LAN стенда
    await ctx.addCookies([{ name: "rt_k", value: KUKA, domain: origin.hostname, path: "/", httpOnly: true, secure: origin.protocol === "https:", sameSite: "Lax" }]);
    await ctx.addInitScript(() => { try { localStorage.setItem("remlab-cookies", "ok"); } catch (_) { /* баннер cookie закрыт, как в e2e/cookies-seen.json */ } });
    const page = await ctx.newPage();
    const oshibki = [];
    page.on("pageerror", (e) => oshibki.push(bez(e.message)));
    const snyat = async (imya) => { await page.screenshot({ path: path.join(OUT, `${pr.imya}-${imya}.png`) }); };
    let podtverzhdeno = false;

    // 1) проверка: тур ДО подтверждения
    vsego++;
    try {
      const r = await page.goto(origin.origin + PUT_TURA, { waitUntil: "load", timeout: 45000 });
      await page.getByRole("button", { name: /Всё верно/ }).first().waitFor({ timeout: 30000 });   // полоса «Совпадает с листом? | Исправить | Всё верно»
      await page.waitForTimeout(3000);
      await snyat("1-proverka");
      gotovo++;
      console.log(`кадр ${pr.imya}-1-proverka.png: код ${r ? r.status() : "?"}, адрес ${new URL(page.url()).pathname}`);
    } catch (e) { console.log(`кадр ${pr.imya}-1-proverka.png: НЕ вышло — ${bez(e.message)}`); }

    // 2) «Всё верно» → 3D (canvas)
    vsego++;
    try {
      await page.getByRole("button", { name: /Всё верно/ }).first().click({ timeout: 10000 });
      console.log(`${pr.imya}: нажата «Всё верно»`);
      podtverzhdeno = true;
      await page.waitForTimeout(2000);
      if (await page.locator('[data-tcf-dlg-act="go"]').count() > 0) throw new Error("страница просит диалог пересборки («Подтвердить») — не нажимаю: это очередь воркера");
      await page.waitForSelector("canvas", { timeout: 60000 }).catch(() => { throw new Error("после «Всё верно» нет canvas за 60 с"); });
      await page.waitForTimeout(7000);
      await snyat("2-tur-3d");
      gotovo++;
      console.log(`кадр ${pr.imya}-2-tur-3d.png: адрес ${new URL(page.url()).pathname}`);
    } catch (e) { console.log(`кадр ${pr.imya}-2-tur-3d.png: НЕ вышло — ${bez(e.message)}`); }

    // 3) вкладка «План квартиры» (2D) — есть только после подтверждения
    vsego++;
    const f3 = `${pr.imya}-3-tur-plan2d.png`;
    try {
      if (!podtverzhdeno) throw new Error("«Всё верно» не нажата — вкладки плана ещё нет");
      const tab = page.getByText("План квартиры", { exact: false }).first();
      await tab.waitFor({ timeout: 20000 }).catch(() => { throw new Error("вкладки «План квартиры» нет и после подтверждения"); });
      await tab.click({ timeout: 10000 });
      await page.waitForTimeout(3000);
      await snyat("3-tur-plan2d");
      gotovo++;
      console.log(`кадр ${f3}: вкладка «План квартиры»`);
    } catch (e) { console.log(`кадр ${f3}: НЕ вышло — ${bez(e.message)}`); }
    console.log(`${pr.imya}: ошибок страницы ${oshibki.length}${oshibki.length ? " — " + oshibki.slice(0, 3).join(" | ") : ""}`);
    await ctx.close();
  }
  await br.close();
  console.log(`кадров ${gotovo} из ${vsego}`);
  process.exit(gotovo === vsego ? 0 : 1);
})().catch((e) => { console.error("kadry: сбой —", bez(e.message)); process.exit(1); });
