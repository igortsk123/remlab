// Z4458: кадры страницы товара (собранной na_stranicu_67.py) — ПК 1400 и телефон 375: «Стало» и «Было», модель должна загрузиться.
// Запуск на cpu1 (через na-azure, рендер только там): node kadry_stranicy_67.mjs <папка страницы> <nNN>
// Печатает строки «KADR <имя>» + base64 PNG и строки «JSON …»; код 1, если модель не загрузилась или есть горизонтальная прокрутка.
import { chromium } from '@playwright/test';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(process.argv[2] || '.');
const TOVAR = process.argv[3] || 'n42';
const NUM = String(parseInt(TOVAR.replace(/\D/g, ''), 10));
const TIP = { '.html': 'text/html; charset=utf-8', '.jpg': 'image/jpeg', '.png': 'image/png', '.json': 'application/json', '.glb': 'model/gltf-binary' };
const srv = http.createServer((q, r) => {
  const u = decodeURIComponent((q.url || '/').split('?')[0]);
  const f = path.join(ROOT, u === '/' ? 'index.html' : u);
  if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { r.statusCode = 404; r.end(); return; }
  r.setHeader('content-type', TIP[path.extname(f)] || 'application/octet-stream');
  fs.createReadStream(f).pipe(r);
});
await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
const url = `http://127.0.0.1:${srv.address().port}/`;
const br = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
let bad = 0;
const kadr = async (page, name) => { const b = await page.screenshot(); console.log('KADR ' + name); console.log(b.toString('base64')); };
for (const [tag, w, h] of [['pk1400', 1400, 900], ['tel375', 375, 800]]) {
  const ctx = await br.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => console.log('PAGEERROR ' + String(e).slice(0, 200)));
  page.on('requestfailed', (q) => { if (q.url().includes('.glb')) console.log('GLB-FAIL ' + q.url()); });
  await page.goto(url, { waitUntil: 'load', timeout: 60000 });
  const sec = page.locator(`section.pair[id$="${NUM}"]`).first();
  await sec.scrollIntoViewIfNeeded();
  const mv = sec.locator('model-viewer');
  const zhdat = async (zn) => {
    const ok = await mv.evaluate((e, t) => new Promise((res) => {
      const gotov = () => e.loaded || e.model;
      if (gotov()) return res(true);
      e.addEventListener('load', () => res(true), { once: true });
      e.addEventListener('error', () => res(false), { once: true });
      setTimeout(() => res(!!gotov()), t);
    }), 90000);
    console.log('JSON ' + tag + ' ' + zn + ' модель загрузилась ' + ok + ' src ' + (await mv.evaluate((e) => e.getAttribute('src') || e.getAttribute('data-src'))));
    if (!ok) bad = 1;
    return ok;
  };
  const kn = await sec.locator('.pe-tg button').allTextContents();
  console.log('JSON ' + tag + ' кнопки ' + JSON.stringify(kn));
  await sec.locator('.pe-tg button[data-v="new"]').click();
  await zhdat('stalo');
  await page.waitForTimeout(1500);
  await kadr(page, tag + '-stalo');
  await sec.locator('.pe-tg button[data-v="was"]').click();
  await page.waitForTimeout(500);
  await mv.evaluate((e) => new Promise((res) => { if (e.loaded) return res(true); e.addEventListener('load', () => res(true), { once: true }); setTimeout(() => res(false), 90000); }));
  await page.waitForTimeout(1500);
  console.log('JSON ' + tag + ' bylo src ' + (await mv.evaluate((e) => e.getAttribute('src') || e.getAttribute('data-src'))));
  await kadr(page, tag + '-bylo');
  const sh = await page.evaluate(() => ({ shir: document.documentElement.scrollWidth, okno: window.innerWidth }));
  console.log('JSON ' + tag + ' прокрутка ' + JSON.stringify(sh));
  if (sh.shir > sh.okno) bad = 1;
  await ctx.close();
}
await br.close();
srv.close();
process.exit(bad);
