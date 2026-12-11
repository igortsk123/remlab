// Кнопка «Доработать» на готовой странице этажей (T-20261208-34, план etazhi-dorabotka-01, Ф3).
//   node tools/etazhi-stranica/sobrat.mjs --site <папка страницы с index.html>
//   node tools/etazhi-stranica/sobrat.mjs --site <папка страницы сотни (t/)> --sotnya   — кладёт `dorabotka-sotni.js`; index.html не правит (его подгружает шаблон тура при `?o=`)
// Кладёт рядом `dorabotka.js` и вписывает в index.html короткую подгрузку: скрипт грузится только по ссылке с ключом `?o=`,
// а кнопка появляется только при включённых ручках (`ETAZHI_DORABOTKA=1`). Без этого страница выглядит как была.
// Повторный запуск переписывает свою же вставку; остальное в папке не трогает. Пересборка страницы генератором вставку стирает —
// после неё запустить ещё раз.

import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import * as esbuild from "esbuild";

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const i = process.argv.indexOf("--site");
const site = i > 0 ? process.argv[i + 1] : null;
if (!site) {
  process.stderr.write("нужна папка страницы: --site <папка с index.html>\n");
  process.exit(2);
}

/** `repo-owner-plan.ts` берём ради двух чистых функций (`ownerPanels`, `planFacts`); его серверные соседи в браузер не идут. */
const bezServera = {
  name: "bez-servera",
  setup(b) {
    b.onResolve({ filter: /^(drizzle-orm|@\/lib\/trial\/(bundle|config|repo-plan|sql))$/ }, (a) =>
      a.importer.endsWith("repo-owner-plan.ts") ? { path: a.path, namespace: "stub" } : undefined);
    b.onLoad({ filter: /.*/, namespace: "stub" }, () => ({
      contents: "export const sql=0,readBundle=0,trialDir=0,readPlanText=0,jsonOf=0,rows=0;", loader: "js",
    }));
  },
};

const sotnya = process.argv.includes("--sotnya");   // страница сотни: свой вход и свои стили, пишется `dorabotka-sotni.js`, index.html не правится (скрипт подгружает сама страница при `?o=`)
const sborka = (define) => esbuild.build({
  entryPoints: [path.join(repo, sotnya ? "lib/etazhi/stranica/index-sotnya.ts" : "lib/etazhi/stranica/index.ts")], bundle: true, write: false, minifyWhitespace: true, minifySyntax: true, format: "iife", platform: "browser",
  target: "es2020", jsx: "automatic", tsconfig: path.join(repo, "tsconfig.json"), loader: { ".module.css": "local-css" }, outdir: "vyhod",
  define: { "process.env.NODE_ENV": '"production"', ...define }, plugins: [bezServera], absWorkingDir: repo, logLevel: "warning", legalComments: "none",
});

const proba = await sborka({ ETAZHI_PLAN_CSS: '""', ETAZHI_STILI: '""' });
const css = (proba.outputFiles.find((f) => f.path.endsWith(".css"))?.text ?? "").replace(/\/\*[\s\S]*?\*\//g, "");
const pravila = (css.match(/[^{}@]+\{[^{}]*\}/g) ?? [])
  .filter((r) => r.slice(0, r.indexOf("{")).split(",").some((s) => /^\.plan_edit_[A-Za-z0-9_-]+$/.test(s.trim())))
  .map((r) => r.replace(/\s*\n\s*/g, "").trim()).join("");
if (!pravila) throw new Error("не нашёл стилей рисунка плана (plan-edit.module.css)");

const stili = readFileSync(path.join(repo, sotnya ? "lib/etazhi/stranica/dorabotka-sotni.css" : "lib/etazhi/stranica/dorabotka.css"), "utf8");
const itog = await sborka({ ETAZHI_PLAN_CSS: JSON.stringify(pravila), ETAZHI_STILI: JSON.stringify(stili) });
const js = itog.outputFiles.find((f) => f.path.endsWith(".js")).text;
const versiya = createHash("sha256").update(js).digest("hex").slice(0, 10);

if (sotnya) {
  writeFileSync(path.join(site, "dorabotka-sotni.js"), js);
  process.stdout.write(`dorabotka-sotni.js ${Math.round(js.length / 1024)} КБ, версия ${versiya}, в ${site}\n`);
  process.exit(0);
}
const index = path.join(site, "index.html");
const vstavka = `<!--dorabotka--><script>if(new URLSearchParams(location.search).has('o')){const s=document.createElement('script');s.src='dorabotka.js?v=${versiya}';document.body.append(s)}</script><!--/dorabotka-->\n`;
const bylo = readFileSync(index, "utf8").replace(/<!--dorabotka-->[\s\S]*?<!--\/dorabotka-->\n/, "");
if (bylo.split("</body>").length !== 2) throw new Error("в index.html не один </body>");
writeFileSync(path.join(site, "dorabotka.js"), js);
writeFileSync(index, bylo.replace("</body>", () => `${vstavka}</body>`));
process.stdout.write(`dorabotka.js ${Math.round(js.length / 1024)} КБ, версия ${versiya}, вписано в ${index}\n`);
