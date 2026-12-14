// Страница сотни (T-41): та же «песочница», что у тура /try (`injectTour`), плюс выбор листа адресом `?p=<лист>`:
// данные берутся из `d/<лист>.json`, своё хранилище браузера (приставка `trial:t41-<лист>:`) на каждый лист.
// Статическая папка, к приложению не ходит. Вызывается после `tools/scout/page_build.mjs`, до `sobrat.mjs --sotnya`:
//   esbuild tools/etazhi-stranica/inject-sotni.ts --bundle --platform=node --tsconfig=tsconfig.json --outfile=<куда>/inject.cjs
//   node <куда>/inject.cjs <страница t/index.html>
// Раньше лежал вне репозитория (`T-20261209-a4-noch/build-main/inject.ts`); перенесён сюда, чтобы разделение хранилища по листам
// проверялось тестом (`tests/unit/etazhi-inject-sotni.test.ts`), а не жило в чужой папке.
import { readFileSync, writeFileSync } from "node:fs";
import { injectTour } from "@/lib/trial/tour-page";

export const SOTNYA_ID = "t41sotnyaetazhimebel01";
/** Выбор листа из адреса — один и тот же текст в приставке хранилища и в подмене данных. */
const LIST = String.raw`var PL=(new URLSearchParams(location.search).get('p')||'').replace(/[^a-z0-9-]/g,'').slice(0,40);`;

/** Страница тура → страница сотни: песочница тура с приставкой хранилища «на лист» и подмена `demo-data.json` на `d/<лист>.json`,
 * список фото комнат — из `foto/<лист>.json` (кадры, снятые заранее: `tools/floorplan/etazhi/render_foto.py`; нет файла — фото нет). */
export function vstavitSotnyu(tour: string): string {
  let html = injectTour(tour, SOTNYA_ID, 0);
  const pre = `var PRE="trial:${SOTNYA_ID}:";`;
  if (!html.includes(pre)) throw new Error("нет строки PRE в песочнице");
  html = html.replace(pre, `${LIST}var PRE="trial:t41-"+PL+":";`);
  const route = `<script>(function(){${LIST}
var F=window.fetch;window.fetch=function(i,o){var u=String(i&&i.url||i);
if(u==='demo-data.json')return F.call(window,'d/'+PL+'.json',o);
if((window.__TOUR_EKRAN||{}).gotovye_foto===true&&(!o||!o.method||o.method==='GET')&&/^\\/api\\/trial\\/[^/?]*\\/photos(\\?|$)/.test(u))return F.call(window,'foto/'+PL+'.json',{cache:'no-store'});
if(u.indexOf('version.json')===0)return Promise.resolve(new Response('{"bundle":0}',{status:200,headers:{'content-type':'application/json'}}));
return F.call(window,i,o);};})();</script>`;
  const end = "})();</script>";
  const at = html.indexOf(end) + end.length;
  if (at < end.length) throw new Error("нет конца песочницы");
  return html.slice(0, at) + route + html.slice(at);
}

// Командная строка: только когда файл запущен как программа (при импорте из теста ничего не читается и не пишется).
if (typeof process !== "undefined" && process.argv[1] && /inject(-sotni)?\.(cjs|ts|js)$/.test(process.argv[1])) {
  const file = process.argv[2];
  if (!file) throw new Error("нужен путь к index.html страницы сотни");
  writeFileSync(file, vstavitSotnyu(readFileSync(file, "utf8")));
  console.log("песочница и выбор листа вставлены:", file);
}
