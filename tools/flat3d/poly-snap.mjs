#!/usr/bin/env node
// СНИМКИ КОМНАТ С КОСЫМИ СТЕНАМИ (А2, план try-kosye-steny-3d-01): кадры `buildRoom` по контуру без страницы тура — для приёмки «косая
// часть построена, углы без щелей, проём на косом ребре». Стенд — `tools/flat3d/poly-snap/entry.ts` (esbuild), программный рендер Chromium.
// Вход — JSON геометрии комнат из `tools/flat3d/poly-snap/dump_geo.py`; на каждую комнату три вида (сверху, на косое ребро, в угол стыка) ×
// 1440×900 и 375×667. Выход — НОВАЯ папка (старые снимки не трогаем).
//   node tools/flat3d/poly-snap.mjs --geo <geo.json> --out <папка> [--only living,bedroom-1]
import { build as esbuild } from "esbuild";
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const args = process.argv.slice(2);
const arg = (k, d) => (args.includes(k) ? args[args.indexOf(k) + 1] : d);
const GEO = arg("--geo");
const OUT = resolve(arg("--out", join(ROOT, ".claude/tmp-ui/poly-snap")));
const ONLY = (arg("--only", "") || "").split(",").filter(Boolean);
if (!GEO) { console.error("нужен --geo <geo.json>"); process.exit(2); }
if (existsSync(OUT)) { console.error(`папка уже есть: ${OUT} — снимки пишем только в новую`); process.exit(2); }
mkdirSync(OUT, { recursive: true });

const bundle = await esbuild({
  entryPoints: [join(ROOT, "tools/flat3d/poly-snap/entry.ts")],
  bundle: true, format: "esm", target: "es2020", write: false, alias: { "@": ROOT }, logLevel: "warning", absWorkingDir: ROOT,
});
const ENTRY = bundle.outputFiles[0].text;
const HTML = `<!doctype html><meta charset="utf-8"><style>html,body{margin:0;height:100%;background:#fff}#view{width:100%;height:100%}</style>
<div id="view"></div><script type="module" src="/entry.js"></script>`;
const server = createServer((req, res) => {
  if (req.url === "/entry.js") { res.writeHead(200, { "content-type": "text/javascript" }); res.end(ENTRY); return; }
  res.writeHead(200, { "content-type": "text/html" }); res.end(HTML);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}/`;

const rooms = JSON.parse(readFileSync(GEO, "utf8")).filter((g) => (!ONLY.length || ONLY.includes(g.id)) && g.poly);
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
try {
  for (const vp of [{ width: 1440, height: 900 }, { width: 375, height: 667 }]) {
    for (const g of rooms) {
      for (const view of ["top", "edge", "corner"]) {
        const tab = await browser.newPage({ viewport: vp });
        const errs = [];
        tab.on("pageerror", (e) => errs.push(String(e).slice(0, 200)));
        await tab.goto(base);
        await tab.waitForFunction("typeof window.polySnap==='function'", null, { timeout: 30000 });
        await tab.evaluate(([x, v]) => window.polySnap(x, v), [g, view]);
        await tab.waitForFunction("document.body.dataset.ready", null, { timeout: 60000 });
        await tab.screenshot({ path: join(OUT, `${g.id}-${view}.${vp.width}.png`), timeout: 180000 });
        if (errs.length) console.error(g.id, view, "ошибки страницы:", errs.slice(0, 2));
        await tab.close();
      }
    }
  }
  console.log(`готово: ${rooms.length} комнат → ${OUT}`);
} finally {
  await browser.close();
  server.close();
}
