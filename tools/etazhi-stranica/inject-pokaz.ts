// Показ «как будет /try» (план pokaz-try-01, дизайн владельца TG 3201): слой поверх собранной страницы сотни, `flat215-demo` не трогает.
// Делает две вещи в папке показа: `index.html` — оболочка по кадру (данные берёт из `pokaz.json`), и в `t/index.html` вставляет
// переходник, который по сообщениям оболочки открывает нужный вид и комнату. Повторный запуск переписывает свою же вставку.
// Вызывается после сборки `t/` (`page_build.mjs` → `inject-sotni.ts`), из корня репозитория:
//   esbuild tools/etazhi-stranica/inject-pokaz.ts --bundle --platform=node --outfile=<куда>/inject-pokaz-sloy.cjs
//   node <куда>/inject-pokaz-sloy.cjs <папка показа>
import { copyFileSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

export type Chasti = { css: string; telo: string; i18n: string; skript: string; vid: string; vidCss: string };

const NACHALO = "<!--pokaz-->";
const KONEC = "<!--/pokaz-->";

/** Старый тур `t/` по прямой ссылке — сразу в новый дизайн, на экран «было | стало» (владелец TG 3296). Внутри оболочки и с любым
 *  служебным параметром (`?staryj=1`, `embed`, `vid`…) страница остаётся как есть — ею пользуются оболочка и проверки. */
export const PEREHOD = `<!--pokaz-g--><script>(function(){var q=new URLSearchParams(location.search),lishnie=false;q.forEach(function(v,k){if(k!=="p"&&k!=="lang")lishnie=true;});if(window.parent!==window||lishnie)return;location.replace(new URL("../?ekran=rezultat"+(q.get("lang")==="en"?"&lang=en":""),location.href).href);})();</script><!--/pokaz-g-->`;
const BYLOE_G = /<!--pokaz-g-->[\s\S]*?<!--\/pokaz-g-->/;

export function chitat(dir = path.join(process.cwd(), "tools/etazhi-stranica")): Chasti {
  const f = (n: string) => readFileSync(path.join(dir, n), "utf8");
  return { css: f("pokaz.css"), telo: f("pokaz-telo.html"), i18n: f("pokaz-i18n.json"), skript: f("pokaz-obolochka.js"),
    vid: f("pokaz-vid.js"), vidCss: f("pokaz-vid.css") };
}

/** `</script` и `<!--` внутри вставляемого текста оборвали бы тег — экранируем. */
const vTeg = (s: string) => s.replace(/<\/(script|style)/gi, "<\\/$1").replace(/<!--/g, "<\\!--");

export function obolochka(c: Chasti): string {
  const i18n = vTeg(JSON.stringify(JSON.parse(c.i18n)));
  return `<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
<title>remlab — квартира в 3D</title>
<style>
${vTeg(c.css)}</style>
</head>
<body>
${c.telo}<script>window.POKAZ_I18N=${i18n};</script>
<script>
${vTeg(c.skript)}</script>
</body>
</html>
`;
}

export function vstavitVid(tour: string, c: Chasti): string {
  const bylo = tour.replace(new RegExp(`${NACHALO}[\\s\\S]*?${KONEC}\\n`), "");
  if (bylo.split("</body>").length !== 2) throw new Error("в странице сотни не один </body>");
  const vstavka = `${NACHALO}<style>\n${vTeg(c.vidCss)}</style><script>\n${vTeg(c.vid)}</script>${KONEC}\n`;
  const golova = bylo.replace(BYLOE_G, "");
  if (!/<head[^>]*>/i.test(golova)) throw new Error("в странице сотни нет <head>");
  return golova.replace(/<head[^>]*>/i, (m) => `${m}${PEREHOD}`).replace("</body>", () => `${vstavka}</body>`);
}

// Командная строка: только когда файл запущен как программа (при импорте из теста ничего не читается и не пишется).
if (typeof process !== "undefined" && process.argv[1] && /inject-pokaz[\w-]*\.(cjs|ts|js)$/.test(process.argv[1])) {
  const site = process.argv[2];
  if (!site) throw new Error("нужна папка показа (в ней t/index.html)");
  const c = chitat();
  const tour = path.join(site, "t/index.html");
  writeFileSync(tour, vstavitVid(readFileSync(tour, "utf8"), c));
  writeFileSync(path.join(site, "index.html"), obolochka(c));
  copyFileSync(path.join(process.cwd(), "tools/etazhi-stranica/pokaz-rieltor.svg"), path.join(site, "rieltor.svg"));
  console.log("показ: оболочка index.html и переходник в t/index.html записаны в", site);
}
