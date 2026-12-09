// Листалка туров этажей: выгрузить 2D-план тура ВЕКТОРОМ (SVG) с живой страницы тура — тот же рисунок и та же мебель, что видит человек в туре
// (план строит сама страница тура из bundle листа; своего рисунка у листалки нет). Стили вшиты в элементы (SVG открывается как есть, без CSS страницы),
// повторы с родителем не пишутся — файл ~в 5 раз меньше. Проверка вектора — `listalka.test.mjs` / кадры с зумом.
//
//   node tools/etazhi/listalka/svgplan.mjs <адрес папки туров .../t/> <папка вывода> <лист,лист,… | @файл> [--potokov N] [--zanovo]
//   адрес — страница тура с `?p=<лист>` (в `<адрес>/?p=…`); готовый файл не трогает, пока нет --zanovo.
import { createRequire } from "node:module";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const argv = process.argv.slice(2);
const flag = (n) => { const k = argv.indexOf(n); return k < 0 ? null : argv.splice(k, 1)[0]; };
const val = (n, d) => { const k = argv.indexOf(n); return k < 0 ? d : +argv.splice(k, 2)[1]; };
const potokov = val("--potokov", 2), zanovo = !!flag("--zanovo");
const [base, out, list] = argv;
if (!base || !out || !list) { console.error("node svgplan.mjs <адрес t/> <папка> <лист,лист | @файл> [--potokov N] [--zanovo]"); process.exit(2); }
const names = (list.startsWith("@") ? readFileSync(list.slice(1), "utf8") : list).split(/[,\s]+/).filter(Boolean);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const { chromium } = createRequire(path.join(root, "package.json"))("@playwright/test");
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });

// свойства: унаследованные пишем только при отличии от родителя, неунаследованные — при отличии от начального значения
const INH = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "font-family", "font-size",
  "font-weight", "text-anchor", "paint-order", "visibility"];
const OWN = { opacity: "1", display: "inline", "dominant-baseline": "auto" };

async function one(name) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  try {
    await page.goto(`${base}?p=${name}&quiz=0&lang=ru`, { waitUntil: "load", timeout: 120000 });
    const tab = page.locator("text=План квартиры").first();
    await tab.waitFor({ timeout: 90000 });
    await page.waitForTimeout(2500);
    const tip = page.locator(".hm-tipw button").first();
    if (await tip.isVisible().catch(() => false)) await tip.click().catch(() => {});
    await tab.click({ timeout: 15000 });
    await page.waitForTimeout(2500);
    const svg = page.locator("svg:has(g[data-tr-furn])").first();
    await svg.waitFor({ timeout: 60000 });
    const res = await svg.evaluate((el, [inh, own]) => {
      const clone = el.cloneNode(true);
      const src = [el, ...el.querySelectorAll("*")], dst = [clone, ...clone.querySelectorAll("*")];
      src.forEach((s, k) => {
        const cs = getComputedStyle(s), par = s.parentElement && s !== el ? getComputedStyle(s.parentElement) : null, d = dst[k];
        const st = [];
        for (const p of inh) { const v = cs.getPropertyValue(p); if (!par || par.getPropertyValue(p) !== v) st.push(`${p}:${v}`); }
        for (const [p, init] of Object.entries(own)) { const v = cs.getPropertyValue(p); if (v !== init) st.push(`${p}:${v}`); }
        d.removeAttribute("class");
        d.removeAttribute("style");
        if (st.length) d.setAttribute("style", st.join(";"));
      });
      const bb = el.getBoundingClientRect();
      if (!clone.getAttribute("viewBox")) clone.setAttribute("viewBox", `0 0 ${Math.round(bb.width)} ${Math.round(bb.height)}`);
      clone.removeAttribute("width"); clone.removeAttribute("height");
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      return { svg: clone.outerHTML, w: bb.width, h: bb.height, n: dst.length, furn: clone.querySelectorAll("[data-tr-furn]").length };
    }, [INH, OWN]);
    writeFileSync(`${out}/${name}.svg`, res.svg);
    console.log(name, "ok", res.n, "эл.", res.furn, "мебели", Math.round(res.w) + "x" + Math.round(res.h), res.svg.length, "байт");
  } catch (e) {
    console.log(name, "ПЛОХО", String(e.message || e).slice(0, 200));
  }
  await ctx.close();
}
const queue = names.filter((n) => zanovo || !existsSync(`${out}/${n}.svg`));
await Promise.all(Array.from({ length: potokov }, async () => { while (queue.length) await one(queue.shift()); }));
await browser.close();
