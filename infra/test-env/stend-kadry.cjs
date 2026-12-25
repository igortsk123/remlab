// Z101 · кадры живой пробы тура на стенде: ПК 1440×900 и телефон 375×667; проверка «фото | 3D план», тур в 3D, вкладка «План квартиры» (2D).
// Запуск (из stend-tur-proba.sh, под remlab-test): node stend-kadry.cjs <id задания> <папка кадров>
// Окружение: STEND_BASE_URL (адрес стенда), STEND_KUKA (кука rt_k), STEND_K (ключ правки задания), G1_NODE_MODULES (node_modules с @playwright/test),
// PLAYWRIGHT_BROWSERS_PATH (как у Г1). Кука и ключ в вывод НЕ идут: печатаются только имена файлов и пути без запроса.
// Сеть — только адрес стенда; платного нет (страницы смотрятся, ничего не нажимается, кроме вкладки «План квартиры»).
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
const STRANICY = [
  { imya: "1-proverka", put: `/try/${ID}/check?lang=ru&k=${K}`, zhdat: null },                 // «Исходная планировка | 3D план»
  { imya: "2-tur-3d", put: `/try/${ID}/tour?lang=ru&k=${K}`, zhdat: "canvas" },                 // тур: 3D
];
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
    for (const st of STRANICY) {
      vsego++;
      const f = `${pr.imya}-${st.imya}.png`;
      try {
        const r = await page.goto(origin.origin + st.put, { waitUntil: "load", timeout: 45000 });
        if (st.zhdat) await page.waitForSelector(st.zhdat, { timeout: 30000 }).catch(() => oshibki.push(`нет ${st.zhdat} за 30 с`));
        await page.waitForTimeout(st.zhdat ? 7000 : 3000);
        await page.screenshot({ path: path.join(OUT, f) });
        gotovo++;
        console.log(`кадр ${f}: код ${r ? r.status() : "?"}, адрес ${new URL(page.url()).pathname}`);
      } catch (e) { console.log(`кадр ${f}: НЕ вышло — ${bez(e.message)}`); }
    }
    vsego++;
    const f2 = `${pr.imya}-3-tur-plan2d.png`;                                                // 2D: вкладка «План квартиры» уже открытого тура
    try {
      const tab = page.getByText("План квартиры", { exact: false }).first();
      if (await tab.count() === 0) throw new Error("вкладки «План квартиры» на странице нет");
      await tab.click({ timeout: 10000 });
      await page.waitForTimeout(3000);
      await page.screenshot({ path: path.join(OUT, f2) });
      gotovo++;
      console.log(`кадр ${f2}: вкладка «План квартиры»`);
    } catch (e) { console.log(`кадр ${f2}: НЕ вышло — ${bez(e.message)}`); }
    console.log(`${pr.imya}: ошибок страницы ${oshibki.length}${oshibki.length ? " — " + oshibki.slice(0, 3).join(" | ") : ""}`);
    await ctx.close();
  }
  await br.close();
  console.log(`кадров ${gotovo} из ${vsego}`);
  process.exit(gotovo === vsego ? 0 : 1);
})().catch((e) => { console.error("kadry: сбой —", bez(e.message)); process.exit(1); });
