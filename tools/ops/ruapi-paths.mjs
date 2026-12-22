#!/usr/bin/env node
// Z101-Г (Astra v3.6): ИСЧЕРПЫВАЮЩИЙ список того, что русский вход `ruapi.rem-lab.online` пропускает — по методам и путям.
// Источник — `caddy/ruapi-paths.json`: `rows` — что ОТКРЫТО (метод × путь, куда идёт), `routes` — решение по КАЖДОЙ ручке приложения
// (`app/**/route.ts`) и каждому её методу: `open` или `closed: причина`. Всё, чего в `rows` нет, на `ruapi.` — 404 (последний `handle`).
// `caddy/ruapi.snippet.caddy` — Caddy-блок, СОБРАННЫЙ из таблицы этим скриптом (он же дословно встроен в `caddy/Caddyfile.rem-lab` — новый прод, Z101 Д1); к боевому `Caddyfile` НЕ подключён (релиз 1, Д3 — только по кнопке владельца).
//   node tools/ops/ruapi-paths.mjs --check   — таблица ↔ код (новая ручка без решения, лишняя строка, платная/служебная ручка открыта, нет лимита) и сниппет ↔ таблица
//   node tools/ops/ruapi-paths.mjs --write   — пересобрать сниппет из таблицы
//   node tools/ops/ruapi-paths.mjs --skeleton — заготовка `routes` для новых ручек (все `closed`) — вставить в таблицу и дописать причину
// Порядок при новой ручке: добавилась `route.ts` → `--check` падает → решение записывается в таблицу (по умолчанию `closed`); открыть — строкой в `rows`.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, "../..");
const METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"];
// Что НЕЛЬЗЯ держать открытым на `ruapi.`: платное (ИИ, прокси, загрузка плана), служебное (ключ приложения, воркер, владелец, трейс), вебхуки.
const FORBIDDEN_OPEN = /workerGuard|workerAuth|workerBound|x-internal-token|INTERNAL_API_TOKEN|trialUpload|"parseLink"|"generate"|ownerKey|ownerReview|signature|webhook/i;

export const loadTable = (root = ROOT) => JSON.parse(fs.readFileSync(path.join(root, "caddy/ruapi-paths.json"), "utf8"));

/** Все `route.ts` приложения и экспортированные методы. */
export function scanRoutes(root = ROOT) {
  const out = [];
  const walk = (dir) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (e.name === "route.ts") {
        const src = fs.readFileSync(p, "utf8");
        const methods = METHODS.filter((m) => new RegExp(`export\\s+(?:async\\s+function|function|const)\\s+${m}\\b`).test(src));
        out.push({ route: path.relative(root, path.dirname(p)).split(path.sep).join("/"), methods, src });
      }
    }
  };
  walk(path.join(root, "app"));
  return out.sort((a, b) => a.route.localeCompare(b.route));
}

const reasonFor = (route, m) => {
  const r = route;
  if (/^app\/api\/internal\//.test(r)) return "служебная: внутренний ключ приложения, снаружи 404";
  if (/\/worker(\/|$)/.test(r)) return "служебная: воркер DEV (Bearer-токен)";
  if (/^app\/api\/(lab|trace)\//.test(r)) return "служебная: страницы владельца и рабочих";
  if (/^app\/api\/(leads|manager-bot|pay)\b/.test(r)) return "вебхук: только api.* (Д4)";
  if (/^app\/api\/(calc\/parse-link|p\/)/.test(r)) return "платная (ИИ, прокси)";
  if (/^app\/api\/trial$/.test(r) && m === "POST") return "платная: загрузка плана (чтение ИИ), лимиты paid";
  if (/^app\/api\/trial\/\[id\]\/photo$/.test(r)) return "платная: фото нейросети и бесплатный рендер — одна ручка, Caddy тело не разделяет";
  if (/^app\/api\/(sends|manager)\b/.test(r)) return "менеджерская цепочка (Д1, ❓217): откроется решением, не по умолчанию";
  if (/^app\/api\/trial\/\[id\]/.test(r)) return "ручка агента (ключ k) или служебная: рамке покупателя не нужна";
  if (/^app\/api\/etazhi\//.test(r)) return "ручка владельца (ключ o): не для рамки";
  if (/^app\/api\/(events|flat|collections|partner)\b/.test(r)) return "страницы сайта; рамка через песочницу их не вызывает (по HAR 6.1 — открыть строкой в rows)";
  return "не для рамки";
};

/** Заготовка `routes`: все решения `closed`, причина по префиксу — вставить в таблицу и поправить. */
export function skeleton(root = ROOT, table = null) {
  const have = table?.routes ?? {};
  const out = {};
  for (const r of scanRoutes(root)) {
    const cur = have[r.route] ?? {};
    out[r.route] = Object.fromEntries(r.methods.map((m) => [m, cur[m] ?? `closed: ${reasonFor(r.route, m)}`]));
  }
  return out;
}

const q = (s) => (/[\s"]/.test(s) ? JSON.stringify(s) : s);

/** Caddy-блок из строк `rows`. Порядок строк — порядок `handle`; последний `handle` отвечает 404. */
export function snippet(table) {
  const L = [];
  L.push("# СОБРАНО `node tools/ops/ruapi-paths.mjs --write` из `caddy/ruapi-paths.json` — руками не править.");
  L.push("# К боевому `Caddyfile` НЕ подключено (релиз 1, Д3 — только по кнопке владельца). Дословно встроен в `caddy/Caddyfile.rem-lab` (Д1) между метками `>>> ruapi` / `<<< ruapi`.");
  L.push("# Общие настройки (`site_common`, `retry_restart`) и обработчики `site_demo`, `site_rt` — сниппеты того файла; здесь — только «что пропускаем».");
  L.push(`${table.host} {`);
  L.push("\timport site_common   # сжатие, журнал без секретов, защитные заголовки (сниппет нового прода `caddy/Caddyfile.rem-lab`)");
  L.push("\t# заслон эксплойта серверных действий Next.js — как в боевом блоке");
  L.push("\t@nextrce {");
  L.push("\t\theader Next-Action *");
  L.push("\t\tnot header_regexp Next-Action ^[0-9a-fA-F]{40,64}$");
  L.push("\t}");
  L.push('\thandle @nextrce {\n\t\trespond "Запрос отклонён." 403\n\t}');
  for (const row of table.rows) {
    const up = row.to === "draft" ? "draft:8099" : "remlab-app:3000";
    L.push("");
    L.push(`\t# ${row.id}: ${row.methods.join(" ")} ${row.path ?? row.path_regexp}${row.planned ? " (будет в релизе 1)" : ""}`);
    L.push(`\t@${row.id} {`);
    L.push(`\t\tmethod ${row.methods.join(" ")}`);
    L.push(row.path ? `\t\tpath ${q(row.path)}` : `\t\tpath_regexp ${row.id} ${row.path_regexp}`);
    L.push("\t}");
    if (row.to === "site") L.push(`\thandle @${row.id} {\n\t\timport site_${row.id}   # обработчик боевого блока, вынесенный в сниппет в релизе 1\n\t}`);
    else L.push(`\thandle @${row.id} {\n\t\treverse_proxy ${up} {\n\t\t\timport retry_restart\n\t\t}\n\t}`);
  }
  L.push("");
  L.push("\t# всё остальное — закрыто: служебные ручки, платные, вебхуки, страницы старого сайта");
  L.push('\thandle {\n\t\trespond "Не найдено" 404\n\t}');
  L.push("}");
  return L.join("\n") + "\n";
}

/** Новый прод (`caddy/Caddyfile.rem-lab`, Z101 Д1): блок ruapi встроен ДОСЛОВНО между метками — тот же текст, что `caddy/ruapi.snippet.caddy`. */
export const NEW_PROD = "caddy/Caddyfile.rem-lab";
const MARK_A = "# >>> ruapi\n", MARK_B = "# <<< ruapi\n";
export function embed(cf, table) {
  const a = cf.indexOf(MARK_A), b = cf.indexOf(MARK_B);
  if (a < 0 || b < a) throw new Error(`в ${NEW_PROD} нет меток «>>> ruapi» / «<<< ruapi»`);
  return cf.slice(0, a + MARK_A.length) + snippet(table) + cf.slice(b);
}

/** Проверка: список проблем (пусто — всё сходится). */
export function check(root = ROOT, tableIn = null) {
  const bad = [];
  const table = tableIn ?? loadTable(root);
  const real = scanRoutes(root);
  const byRoute = new Map(real.map((r) => [r.route, r]));
  const ids = new Set();
  for (const row of table.rows) {
    if (ids.has(row.id)) bad.push(`строка ${row.id}: повтор id`);
    ids.add(row.id);
    if (!/^[a-z0-9_]+$/.test(row.id)) bad.push(`строка ${row.id}: id только a-z0-9_`);
    if (!row.methods?.length || row.methods.some((m) => !METHODS.includes(m))) bad.push(`строка ${row.id}: методы`);
    if (!!row.path === !!row.path_regexp) bad.push(`строка ${row.id}: нужен ровно один из path / path_regexp`);
    if (row.path_regexp) { try { new RegExp(row.path_regexp); } catch { bad.push(`строка ${row.id}: регулярка не компилируется`); } }
    if (row.path && /\*[^/]|\*$/.test(row.path.replace(/\/\*$/, ""))) bad.push(`строка ${row.id}: звезда только в конце пути (/…/*)`);
    if (!["app", "draft", "site"].includes(row.to)) bad.push(`строка ${row.id}: to = app | draft | site`);
    if (row.route && !byRoute.has(row.route) && !row.planned) bad.push(`строка ${row.id}: ручки ${row.route} нет в приложении`);
  }
  // каждая ручка и каждый её метод — решение в таблице; лишнее в таблице — тоже ошибка
  for (const r of real) {
    const dec = table.routes[r.route];
    if (!dec) { bad.push(`ручка ${r.route}: нет решения в caddy/ruapi-paths.json (open / closed: причина)`); continue; }
    for (const m of r.methods) {
      const d = dec[m];
      if (typeof d !== "string" || !/^(open|closed: .+)$/.test(d)) { bad.push(`ручка ${r.route} ${m}: нет решения «open» или «closed: причина»`); continue; }
      const opened = table.rows.some((row) => row.route === r.route && row.methods.includes(m));
      if (d === "open" && !opened) bad.push(`ручка ${r.route} ${m}: «open» без строки в rows`);
      if (d !== "open" && opened) bad.push(`ручка ${r.route} ${m}: открыта в rows, а в routes — «closed»`);
      if (d === "open") {
        if (/^app\/api\//.test(r.route)) {
          if (FORBIDDEN_OPEN.test(r.src)) bad.push(`ручка ${r.route} ${m}: платная/служебная/вебхук — на ruapi открывать нельзя`);
          const row = table.rows.find((x) => x.route === r.route && x.methods.includes(m));
          if (!/\bguard\(/.test(r.src) && !row?.nolimit) bad.push(`ручка ${r.route} ${m}: открыта без лимита (guard) и без пометки nolimit с причиной`);
        }
      }
    }
    for (const m of Object.keys(dec)) if (!r.methods.includes(m)) bad.push(`ручка ${r.route}: в таблице метод ${m}, в коде его нет`);
  }
  for (const k of Object.keys(table.routes)) if (!byRoute.has(k)) bad.push(`в таблице ручка ${k}, в приложении её нет`);
  // открыто только то, что сказано строкой; платное и служебное draft-сервиса — закрыто явно
  for (const row of table.rows) {
    if (row.to === "draft" && !/^\/api\/(render\/frame|job)$/.test(row.path ?? "")) bad.push(`строка ${row.id}: сервис кадров — на ruapi только /api/render/frame и /api/job`);
    if (/^\/api\/(internal|lab|trace|leads|manager|pay|calc|p)\b/.test(row.path ?? "")) bad.push(`строка ${row.id}: служебный/платный префикс открыт`);
    if (row.path === "/api/trial" || row.path === "/api/trial/*") bad.push(`строка ${row.id}: /api/trial и /api/trial/* целиком открывать нельзя — только перечисленные ручки`);
  }
  const sn = path.join(root, "caddy/ruapi.snippet.caddy");
  if (!fs.existsSync(sn) || fs.readFileSync(sn, "utf8") !== snippet(table)) bad.push("caddy/ruapi.snippet.caddy не совпадает с таблицей: node tools/ops/ruapi-paths.mjs --write");
  const np = path.join(root, NEW_PROD);
  if (!fs.existsSync(np)) bad.push(`${NEW_PROD} нет (новый прод, Z101 Д1)`);
  else { try { if (embed(fs.readFileSync(np, "utf8"), table) !== fs.readFileSync(np, "utf8")) bad.push(`${NEW_PROD}: встроенный блок ruapi не совпадает со сниппетом: node tools/ops/ruapi-paths.mjs --write`); } catch (e) { bad.push(String(e.message)); } }
  const cf = fs.readFileSync(path.join(root, "caddy/Caddyfile"), "utf8");
  if (/ruapi\.rem-lab\.online/.test(cf) && !process.env.RUAPI_RELEASE1) bad.push("боевой Caddyfile уже содержит ruapi — список должен идти из сниппета (релиз 1): задайте RUAPI_RELEASE1=1 и сверьте вручную");
  return bad;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const a = process.argv[2];
  if (a === "--write") {
    fs.writeFileSync(path.join(ROOT, "caddy/ruapi.snippet.caddy"), snippet(loadTable()));
    const np = path.join(ROOT, NEW_PROD);
    if (fs.existsSync(np)) fs.writeFileSync(np, embed(fs.readFileSync(np, "utf8"), loadTable()));
    console.log(`caddy/ruapi.snippet.caddy собран${fs.existsSync(np) ? `, блок встроен в ${NEW_PROD}` : ""}`);
  } else if (a === "--skeleton") {
    let t = null;
    try { t = loadTable(); } catch { /* таблицы ещё нет */ }
    console.log(JSON.stringify(skeleton(ROOT, t), null, 1));
  } else {
    const bad = check();
    for (const b of bad) console.log("FAIL " + b);
    console.log(bad.length ? `ruapi-paths: ${bad.length} проблем` : "ruapi-paths: OK");
    process.exit(bad.length ? 1 : 0);
  }
}
