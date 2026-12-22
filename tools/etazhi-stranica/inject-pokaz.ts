// Показ «как будет /try» (план pokaz-try-01, дизайн владельца TG 3201): слой поверх собранной страницы сотни, `flat215-demo` не трогает.
// Делает три вещи в папке показа: `index.html` — оболочка по кадру маленьким первым ответом + `pokaz-oform.css` и `pokaz-skript.js` (Z114; данные берёт из `pokaz.json`), в `t/index.html` вставляет
// переходник, который по сообщениям оболочки открывает нужный вид и комнату, и пишет `t/sheets.json` — только тур показа (Z114).
// Повторный запуск переписывает свою же вставку.
// Вызывается после сборки `t/` (`page_build.mjs` → `inject-sotni.ts`), из корня репозитория:
//   esbuild tools/etazhi-stranica/inject-pokaz.ts --bundle --platform=node --outfile=<куда>/inject-pokaz-sloy.cjs
//   node <куда>/inject-pokaz-sloy.cjs <папка показа>
import { copyFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

import { type Chasti, obolochka, obolochkaFaily, type Vetki, vstavitPerehodnik } from "../../lib/trial/pokaz-sloy";
// @ts-expect-error — .mjs без типов (тот же файл запускается из командной строки)
import { proveritPapku, sheetsIndex } from "../flat3d/sotnya-sheets.mjs";

export { type Chasti, obolochka };

/** Список туров показа (Z114, владелец TG 4456: «зачем запрашивает три тура — убери»): только тур, который показываем, и только с его файлами.
 *  Страница тура просит файлы соседей из списка заранее и картинку листа из `list` — чужих туров и пустых ссылок в списке быть не должно.
 *  `estD(id)` — есть `t/d/<id>.json`, `estList(id)` — есть `img/<id>-list.jpg`. Тура показа нет в папке — показ не собран: ошибка, а не пустой список. */
export function listyPokaza(plan: string, estD: (id: string) => boolean, estList: (id: string) => boolean): { sheets: { id: string; list?: string }[]; index?: string } {
  if (!plan || !estD(plan)) throw new Error(`тура показа «${plan}» нет в папке (t/d/${plan}.json) — показ не собран`);
  return sheetsIndex([plan], estList, "../") as { sheets: { id: string; list?: string }[]; index?: string };
}

/** Старый тур `t/` по прямой ссылке — сразу в новый дизайн, на экран «было | стало» (владелец TG 3296). Внутри оболочки и с любым
 *  служебным параметром (`?staryj=1`, `embed`, `vid`…) страница остаётся как есть — ею пользуются оболочка и проверки.
 *  Параметры, которые понимает САМА оболочка (`lang`, `live` — включить/выключить 3D на программном рендере), переходу не мешают и едут на новую
 *  страницу: ссылка владельца с `&live=force` иначе осталась бы старой страницей (TG 5683). Новый такой параметр — в СКВОЗНЫЕ. */
export const SKVOZNYE = { p: /^[\w-]{1,40}$/, lang: /^(ru|en)$/, live: /^(force|0)$/ } as const;
export const PEREHOD = `<!--pokaz-g--><script>(function(){var S={p:${SKVOZNYE.p.toString()},lang:${SKVOZNYE.lang.toString()},live:${SKVOZNYE.live.toString()}},q=new URLSearchParams(location.search),lishnie=false,hvost="";q.forEach(function(v,k){if(!Object.prototype.hasOwnProperty.call(S,k))lishnie=true;});if(window.parent!==window||lishnie)return;["lang","live"].forEach(function(k){if(S[k].test(q.get(k)||""))hvost+="&"+k+"="+q.get(k);});location.replace(new URL("../?ekran=rezultat"+hvost,location.href).href);})();</script><!--/pokaz-g-->`;
const BYLOE_G = /<!--pokaz-g-->[\s\S]*?<!--\/pokaz-g-->/;

/** Пороги «Развернуться у стены» — правило `tools/scout/rules/razvernutsya-u-steny.json` (без пояснений `_…`); нет файла — `null`, кнопки в слое нет. */
function pravilaRazvernutsya(dir: string): string {
  try {
    const j = JSON.parse(readFileSync(path.join(dir, "..", "scout", "rules", "razvernutsya-u-steny.json"), "utf8")) as Record<string, unknown>;
    return JSON.stringify(Object.fromEntries(Object.entries(j).filter(([k]) => !k.startsWith("_"))));
  } catch { return "null"; }
}

export function chitat(dir =path.join(process.cwd(), "tools/etazhi-stranica")): Chasti {
  const f = (n: string) => readFileSync(path.join(dir, n), "utf8");
  return { css: f("pokaz.css"), telo: f("pokaz-telo.html"), i18n: f("pokaz-i18n.json"), skript: `${f("pokaz-shtorka.js")}\n${f("pokaz-foto.js")}\n${f("pokaz-obolochka.js")}`,
    vid: f("pokaz-vid.js").replace("/*RAZV*/null", () => pravilaRazvernutsya(dir)), vidCss: f("pokaz-vid.css"), vetki: JSON.parse(f("pokaz-vetki.json")) as Vetki };
}

export function vstavitVid(tour: string, c: Chasti): string {
  const golova = tour.replace(BYLOE_G, "");
  if (!/<head[^>]*>/i.test(golova) || !golova.includes("</body>")) throw new Error("в странице сотни нет <head> или </body>");
  return vstavitPerehodnik(golova.replace(/<head[^>]*>/i, (m) => `${m}${PEREHOD}`), c);
}

/** Файлы слоя одним куском для боевого тура (`lib/trial/tour-novyj.ts`): в образ сайта `tools/` целиком не входит. */
export const sobratSloy = (dir = path.join(process.cwd(), "tools/etazhi-stranica")): void =>
  writeFileSync(path.join(dir, "pokaz-sloy.json"), `${JSON.stringify(chitat(dir), null, 1)}\n`);

// Командная строка: только когда файл запущен как программа (при импорте из теста ничего не читается и не пишется).
if (typeof process !== "undefined" && process.argv[1] && /inject-pokaz[\w-]*\.(cjs|ts|js)$/.test(process.argv[1])) {
  const site = process.argv[2];
  if (!site) throw new Error("нужна папка показа (в ней t/index.html) или --sloy");
  if (site === "--sloy") { sobratSloy(); process.exit(0); }
  const c = chitat();
  const tour = path.join(site, "t/index.html");
  writeFileSync(tour, vstavitVid(readFileSync(tour, "utf8"), c));
  for (const [imya, tekst] of Object.entries(obolochkaFaily(c))) writeFileSync(path.join(site, imya), tekst);   // маленький index.html + оформление и скрипт файлами (Z114)
  for (const vetka of Object.keys(c.vetki ?? {})) writeFileSync(path.join(site, `index-${vetka}.html`), obolochka(c, undefined, vetka));   // ветки — из той же сборки, одной командой
  copyFileSync(path.join(process.cwd(), "tools/etazhi-stranica/pokaz-rieltor.svg"), path.join(site, "rieltor.svg"));
  const plan = String((JSON.parse(readFileSync(path.join(site, "pokaz.json"), "utf8")) as { plan?: unknown }).plan ?? "");
  writeFileSync(path.join(site, "t/sheets.json"), JSON.stringify(listyPokaza(plan, (id) => existsSync(path.join(site, "t/d", `${id}.json`)),
    (id) => existsSync(path.join(site, "img", `${id}-list.jpg`)))));
  const bez = proveritPapku(site) as string[];   // та же проверка, что у выкладки (`publish-test-dir.sh`)
  if (bez.length) throw new Error(`t/sheets.json: туры без файлов — ${bez.join("; ")}`);
  console.log("показ: оболочка index.html (+ pokaz-oform.css, pokaz-skript.js) и переходник в t/index.html записаны в", site);
}
