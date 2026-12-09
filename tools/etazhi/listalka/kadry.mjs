// Кадры листалки: ПК 1280×800 и телефон 375×667; план — обычный и с приближением ×6 (8 щелчков колеса по 1,25), полный экран.
//   node tools/etazhi/listalka/kadry.mjs <папка страницы (index.html)> <папка кадров> <лист№,лист№,…>   (сервер статики поднимает сам)
import { createRequire } from "node:module";
import { mkdirSync, readFileSync, existsSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const [site, out, nums] = process.argv.slice(2);
if (!site || !out || !nums) { console.error("node kadry.mjs <папка страницы> <папка кадров> <e015,e001>"); process.exit(2); }
mkdirSync(out, { recursive: true });
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const { chromium } = createRequire(path.join(root, "package.json"))("@playwright/test");
const TYPES = { ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".jpg": "image/jpeg" };
const srv = http.createServer((q, r) => {
  const f = path.join(path.resolve(site), decodeURIComponent(q.url.split("?")[0].replace(/^\/$/, "/index.html")));
  if (!f.startsWith(path.resolve(site)) || !existsSync(f)) { r.writeHead(404); r.end(); return; }
  r.writeHead(200, { "content-type": TYPES[path.extname(f)] || "application/octet-stream" }); r.end(readFileSync(f));
}).listen(0);
const base = `http://127.0.0.1:${srv.address().port}/`;
const browser = await chromium.launch();
const prof = { pk: { viewport: { width: 1280, height: 800 } }, tel: { viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } };
for (const [pn, opt] of Object.entries(prof)) {
  const ctx = await browser.newContext(opt), page = await ctx.newPage();
  for (const n of nums.split(",")) {
    await page.goto(`${base}#${n}`, { waitUntil: "load" });
    await page.waitForSelector("#pp svg", { timeout: 20000 });
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${out}/${n}-${pn}-obychnyj.png` });
    const box = await page.locator("#pp").boundingBox();
    const cx = box.x + box.width * 0.25, cy = box.y + box.height * 0.5;
    await page.mouse.move(cx, cy);
    for (let i = 0; i < 8; i++) { await page.mouse.wheel(0, -100); await page.waitForTimeout(40); }
    await page.waitForTimeout(300);
    const vb = await page.locator("#pp svg").getAttribute("viewBox");
    await page.screenshot({ path: `${out}/${n}-${pn}-zoom6.png` });
    console.log(n, pn, "viewBox после зума:", vb);
    await page.locator("#pp button[data-a=full]").click();
    await page.waitForSelector("#fs.on svg", { timeout: 10000 });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${out}/${n}-${pn}-ves-ekran.png` });
    await page.click("#fsx");
  }
  await ctx.close();
}
await browser.close();
srv.close();
