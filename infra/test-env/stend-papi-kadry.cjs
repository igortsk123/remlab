// Z120 · кадры живой проверки API партнёра на стенде: кабинет партнёра («Задания», «Лимит», «Ключи») на ПК 1440×900 и телефоне 375×667,
// «Партнёры» админки на ПК и чертёж stend-001.svg картинкой. Только смотрит: ничего не нажимает и не меняет.
// Запуск (из stend-papi-zhivaya.sh, под remlab-test): node stend-papi-kadry.cjs <папка кадров>
// Окружение: STEND_BASE_URL, STEND_KUKA (кука rt_k), LK_KUKA (lk_partner), ADMIN_KUKA (lk_admin), G1_NODE_MODULES, PLAYWRIGHT_BROWSERS_PATH.
// Куки в вывод НЕ идут: печатаются только имена файлов, код ответа и путь страницы без запроса.
"use strict";
const fs = require("node:fs");
const path = require("node:path");

const [OUT] = process.argv.slice(2);
const BASE = process.env.STEND_BASE_URL || "";
const KUKA = process.env.STEND_KUKA || "";
const LK = process.env.LK_KUKA || "";
const ADM = process.env.ADMIN_KUKA || "";
const NM = process.env.G1_NODE_MODULES || "";
if (!OUT || !BASE || !KUKA || !LK || !NM) { console.error("kadry: нужны <папка> и STEND_BASE_URL, STEND_KUKA, LK_KUKA, G1_NODE_MODULES"); process.exit(2); }

const { chromium } = require(path.join(NM, "@playwright", "test"));
const origin = new URL(BASE);
const bez = (s) => [KUKA, LK, ADM].filter(Boolean).reduce((t, k) => t.split(k).join("***"), String(s)).slice(0, 160);
const PROFILI = [
  { imya: "pk", opts: { viewport: { width: 1440, height: 900 } } },
  { imya: "375", opts: { viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } },
];
const STRANICY = [
  { imya: "1-zadaniya", put: "/lk/zadaniya" },
  { imya: "2-limit", put: "/lk/limit" },
  { imya: "3-klyuchi", put: "/lk/klyuchi" },
];
const kuka = (name, value) => ({ name, value, domain: origin.hostname, path: "/", httpOnly: true, secure: origin.protocol === "https:", sameSite: "Lax" });

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const br = await chromium.launch();
  let vsego = 0, gotovo = 0;
  const snyat = async (ctx, imya, put, polnyj) => {
    vsego++;
    const page = await ctx.newPage();
    try {
      const r = await page.goto(origin.origin + put, { waitUntil: "networkidle", timeout: 45000 });
      await page.waitForTimeout(1500);
      await page.screenshot({ path: path.join(OUT, `${imya}.png`), fullPage: !!polnyj });
      gotovo++;
      console.log(`кадр ${imya}.png: код ${r ? r.status() : "?"}, адрес ${new URL(page.url()).pathname}`);
    } catch (e) { console.log(`кадр ${imya}.png: НЕ вышло — ${bez(e.message)}`); }
    await page.close();
  };
  for (const pr of PROFILI) {
    const ctx = await br.newContext({ ...pr.opts, ignoreHTTPSErrors: true });   // УЦ стенда браузеру не известен; адрес — LAN стенда
    await ctx.addCookies([kuka("rt_k", KUKA), kuka("lk_partner", LK)]);
    await ctx.addInitScript(() => { try { localStorage.setItem("remlab-cookies", "ok"); } catch (_) { /* баннер cookie закрыт */ } });
    for (const s of STRANICY) await snyat(ctx, `${pr.imya}-${s.imya}`, s.put, pr.imya === "pk");
    await ctx.close();
  }
  if (ADM) {
    const ctx = await br.newContext({ ...PROFILI[0].opts, ignoreHTTPSErrors: true });
    await ctx.addCookies([kuka("rt_k", KUKA), kuka("lk_admin", ADM)]);
    await ctx.addInitScript(() => { try { localStorage.setItem("remlab-cookies", "ok"); } catch (_) { /* баннер cookie закрыт */ } });
    await snyat(ctx, "pk-4-admin-partnery", "/admin/partners", true);
    await ctx.close();
  }
  const svg = path.join(OUT, "stend-001.svg");
  if (fs.existsSync(svg)) {
    vsego++;
    const ctx = await br.newContext({ viewport: { width: 1200, height: 900 } });
    const page = await ctx.newPage();
    try {
      await page.setContent(`<html><body style="margin:0;background:#fff">${fs.readFileSync(svg, "utf8")}</body></html>`);
      await page.evaluate(() => { const s = document.querySelector("svg"); if (s) { s.style.width = "1200px"; s.style.height = "auto"; } });
      await page.screenshot({ path: path.join(OUT, "5-chertezh-svg.png"), fullPage: true });
      gotovo++;
      console.log("кадр 5-chertezh-svg.png: чертёж stend-001");
    } catch (e) { console.log(`кадр 5-chertezh-svg.png: НЕ вышло — ${bez(e.message)}`); }
    await ctx.close();
  }
  await br.close();
  console.log(`кадров ${gotovo} из ${vsego}`);
  process.exit(gotovo === vsego ? 0 : 1);
})().catch((e) => { console.error("kadry: сбой —", bez(e.message)); process.exit(1); });
