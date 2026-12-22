#!/usr/bin/env node
// СПИСОК ЛИСТОВ СОТНИ ДЛЯ ЛИСТАЛКИ (T-20261209-a4-noch Н1): `<сайт>/t/sheets.json` — по нему страница тура (`tools/scout/flat215-demo/index.html`, блок «ЛИСТАЛКА СОТНИ»)
// листает листы стрелками/свайпом и ставит рядом исходный лист. Листы — `t/d/<лист>.json` по порядку имён (e001-…, e002-…); исходный лист — `img/<лист>-list.jpg`
// рядом с `t/` (адрес — от страницы: `../img/…`); нет картинки — у листа нет поля `list` (колонки исходного листа не будет). Нет файла — листалки нет.
//   node tools/flat3d/sotnya-sheets.mjs --site <папка сайта> [--index ../]
//   node tools/flat3d/sotnya-sheets.mjs --site <папка сайта> --check   — ничего не пишет: rc=1, если в списке тур без `t/d/<лист>.json` или без своей картинки листа
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** Порядок листов — по имени; `hasList(id)` — есть ли исходный лист. Чистая функция (тест). */
export function sheetsIndex(ids, hasList, index = "../") {
  const sheets = [...new Set(ids)].filter((id) => /^[a-z0-9-]{2,40}$/.test(id)).sort().map((id) => (hasList(id) ? { id, list: `../img/${id}-list.jpg` } : { id }));
  return { sheets, ...(index ? { index } : {}) };
}

/**
 * ТУР БЕЗ ФАЙЛОВ В СПИСКЕ — БРАК ВЫКЛАДКИ (Z114, владелец TG 4443/4456): страница тура сама просит файлы соседей из списка (`warm`) и картинку
 * исходного листа — тур, которого нет в папке, даёт 404 и лишние запросы при открытии. Чистая функция (тест): `j` — `t/sheets.json`,
 * `estD(id)` — есть ли `t/d/<id>.json`, `estList(put)` — есть ли картинка по адресу `list` (от папки `t/`). Пусто — список честный.
 */
export function listyBezFajlov(j, estD, estList) {
  if (!j || !Array.isArray(j.sheets)) return ["в sheets.json нет списка sheets"];
  return j.sheets.flatMap((x) => {
    const id = x && typeof x.id === "string" ? x.id : "";
    if (!/^[a-z0-9-]{2,40}$/.test(id)) return [`лист без годного id: ${JSON.stringify(x).slice(0, 60)}`];
    const out = estD(id) ? [] : [`${id}: нет t/d/${id}.json`];
    if (x.list && !estList(x.list)) out.push(`${id}: нет исходного листа ${x.list}`);
    return out;
  });
}

/** Проверка папки сайта (`--check`): `t/sheets.json` против файлов рядом. Нет списка — проверять нечего. */
export function proveritPapku(root) {
  const f = join(root, "t", "sheets.json");
  if (!existsSync(f)) return [];
  let j;
  try { j = JSON.parse(readFileSync(f, "utf8")); } catch (e) { return [`t/sheets.json не читается: ${e.message}`]; }
  return listyBezFajlov(j, (id) => existsSync(join(root, "t", "d", `${id}.json`)), (put) => !/^(\/|[a-z]+:)/i.test(put) && existsSync(resolve(root, "t", put)));
}

/**
 * ПУТИ КАРТИНОК ТУРА — ОТНОСИТЕЛЬНО СТРАНИЦЫ (T-20261209-a2-noch, находка a4): `img/…` (общая папка демо) или `../dimg/…` (свои плитки выкладки), либо полный https-адрес.
 * Путь с «/» в начале (`/test/<папка выкладки>/dimg/…`) привязывает тур к имени папки, где его выложили: на другом стенде файлов там нет, фото пропадают.
 * Чистая функция (тест): возвращает все такие строки тура (любая глубина), пусто — тур в порядке.
 */
export function absoluteImagePaths(node, out = []) {
  if (typeof node === "string") { if (/^\/(?!\/)/.test(node) && /\.(?:jpe?g|png|webp|avif|gif)(?:\?.*)?$/i.test(node)) out.push(node); }
  else if (Array.isArray(node)) node.forEach((v) => absoluteImagePaths(v, out));
  else if (node && typeof node === "object") Object.values(node).forEach((v) => absoluteImagePaths(v, out));
  return out;
}

if (process.argv[1] && import.meta.url && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {   // вшитый в сборку cjs (inject-pokaz) — только функции
  const a = process.argv.slice(2);
  const arg = (k, d) => (a.includes(k) ? a[a.indexOf(k) + 1] : d);
  const site = arg("--site");
  if (!site) { console.error("нужен --site <папка сайта: t/d/*.json, img/*-list.jpg>"); process.exit(2); }
  const root = resolve(site.replace(/^~/, process.env.HOME ?? ""));
  if (a.includes("--check")) {   // только проверка, ничего не пишет: выкладка (`publish-test-dir.sh`) и показ (`inject-pokaz`) зовут перед отдачей
    const bad = proveritPapku(root);
    if (bad.length) { console.error(`t/sheets.json: туров без файлов ${bad.length} — убрать из списка (пересобрать: sotnya-sheets.mjs --site):\n  ${bad.slice(0, 10).join("\n  ")}`); process.exit(1); }
    console.log(`t/sheets.json: у всех туров файлы на месте (${root})`);
    process.exit(0);
  }
  const ids = readdirSync(join(root, "t", "d")).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));
  const bad = ids.flatMap((id) => {
    const abs = absoluteImagePaths(JSON.parse(readFileSync(join(root, "t", "d", `${id}.json`), "utf8")));
    return abs.length ? [`${id}: ${abs.length} (напр. ${abs[0]})`] : [];
  });
  if (bad.length) {
    console.error(`пути картинок с «/» в начале (должны быть относительно страницы: ../dimg/… или img/…) — листов ${bad.length}:\n  ${bad.slice(0, 10).join("\n  ")}`);
    process.exit(1);
  }
  const out = sheetsIndex(ids, (id) => existsSync(join(root, "img", `${id}-list.jpg`)), arg("--index", "../"));
  writeFileSync(join(root, "t", "sheets.json"), JSON.stringify(out));
  console.log(`листов: ${out.sheets.length}, с исходным листом: ${out.sheets.filter((s) => s.list).length} → ${join(root, "t", "sheets.json")}`);
}
