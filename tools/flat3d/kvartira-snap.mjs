#!/usr/bin/env node
// КАДРЫ «ВСЯ КВАРТИРА» ЖИВЫМ ДВИЖКОМ (T-20261209-04 п.9): тур этажей `d/<лист>.json` → все комнаты по плану → кадры «сверху»/«аксонометрия».
// Модели и картинки — с прода через прокси с кэшем на диске (как `variant-snap.mjs`); свои файлы `/flat3d/*` — из `public/` worktree.
//   node tools/flat3d/kvartira-snap.mjs --data <лист>.json --out <НОВАЯ папка> [--variant <id>] [--layout plan|ladder] [--views top,axon]
//        [--sizes 1440x900,375x667] [--rt <rt-meshes.json>] [--cache <папка кэша>]
import { build as esbuild } from "esbuild";
import { createServer } from "node:http";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { homedir } from "node:os";
import { chromium } from "@playwright/test";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const args = process.argv.slice(2);
const arg = (k, d) => (args.includes(k) ? args[args.indexOf(k) + 1] : d);
const PROD = "https://remont-lab.online";
const home = (p) => resolve(p.replace(/^~/, homedir()));
const OUT = arg("--out") ? home(arg("--out")) : null;
const SIZES = arg("--sizes", "1440x900,375x667").split(",").map((s) => s.split("x").map(Number));
const VIEWS = arg("--views", "top,axon").split(",").filter(Boolean);
const LAYOUT = arg("--layout", "plan");
const CACHE = home(arg("--cache") ?? join(homedir(), "remlab-logs", "snap-cache"));
if (!OUT || !arg("--data")) { console.error("нужны --out <новая папка> и --data <лист>.json"); process.exit(2); }
if (existsSync(OUT)) { console.error(`папка уже есть: ${OUT} — снимки пишем только в новую`); process.exit(2); }
mkdirSync(OUT, { recursive: true });
mkdirSync(CACHE, { recursive: true });

const page = await esbuild({
  entryPoints: [join(ROOT, "tools/flat3d/kvartira-snap/entry.ts")], bundle: true, format: "esm", target: "es2020", write: false,
  alias: { "@": ROOT }, logLevel: "warning", absWorkingDir: ROOT,
  define: { __ENGINE_BUILD__: JSON.stringify("kvartira-snap"), "process.env.NEXT_PUBLIC_FLAT3D_MESH_BASE": "undefined", "process.env.NEXT_PUBLIC_FLAT3D_RT_BASE": "undefined" },
});
const ENTRY = page.outputFiles[0].text;
const HTML = `<!doctype html><meta charset="utf-8"><style>html,body{margin:0;background:#fff}</style><canvas id="view"></canvas><script type="module" src="/entry.js"></script>`;
const TYPES = { ".js": "text/javascript", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".glb": "model/gltf-binary", ".wasm": "application/wasm", ".json": "application/json" };
const PUBLIC = [join(ROOT, "public"), resolve(ROOT, "../../../public")];
const LOCAL = /^\/(flat3d)\//;

const server = createServer(async (req, res) => {
  const url = decodeURIComponent(req.url ?? "/");
  const path = url.split("?")[0];
  if (path === "/" || path === "/demo/") { res.writeHead(200, { "content-type": "text/html" }).end(HTML); return; }
  if (path === "/entry.js") { res.writeHead(200, { "content-type": "text/javascript" }).end(ENTRY); return; }
  const type = TYPES[extname(path)] ?? "application/octet-stream";
  if (LOCAL.test(path)) for (const dir of PUBLIC) if (existsSync(join(dir, path))) { res.writeHead(200, { "content-type": type }).end(readFileSync(join(dir, path))); return; }
  const f = join(CACHE, createHash("sha1").update(url).digest("hex") + extname(path));
  try {
    let body;
    if (existsSync(f)) body = readFileSync(f);
    else {
      const r = await fetch(PROD + url);
      if (!r.ok) { res.writeHead(r.status).end(); return; }
      body = Buffer.from(await r.arrayBuffer());
      writeFileSync(f, body);
    }
    res.writeHead(200, { "content-type": type }).end(body);
  } catch { res.writeHead(502).end(); }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}/demo/`;
const save = (name, url) => writeFileSync(join(OUT, name), Buffer.from(url.split(",")[1], "base64"));

const data = JSON.parse(readFileSync(home(arg("--data")), "utf8"));
const variantId = arg("--variant") ?? (data.variants ?? []).find((v) => v.id)?.id;
const rt = arg("--rt") ? JSON.parse(readFileSync(home(arg("--rt")), "utf8")).meshes ?? JSON.parse(readFileSync(home(arg("--rt")), "utf8"))
  : (await (await fetch(`${PROD}/demo/rt-meshes.json`)).json()).meshes;
const report = [];
for (const [w, h] of SIZES) {
  const browser = await chromium.launch({ ignoreDefaultArgs: ["--disable-dev-shm-usage"], args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const tab = await browser.newPage({ viewport: { width: w, height: h } });
  const errs = [];
  tab.on("pageerror", (e) => errs.push(String(e.message)));
  await tab.goto(base);
  await tab.waitForFunction(() => typeof window.kvSnap === "function");
  const got = await tab.evaluate((c) => window.kvSnap(c), { data, variantId, rt, layout: LAYOUT, views: VIEWS, lite: w < 600, width: w, height: h });
  await browser.close();
  for (const [view, url] of Object.entries(got.frames)) save(`${variantId}.${LAYOUT}.${view}.${w}x${h}.jpg`, url);
  report.push({ size: `${w}x${h}`, layout: LAYOUT, readyMs: got.readyMs, rooms: got.rooms, info: got.info, errs });
  console.log(`${variantId} ${w}x${h} ${LAYOUT}: ready ${got.readyMs} мс, комнат ${got.rooms.length}${errs.length ? ` · ОШИБКИ ${errs.join("; ")}` : ""}`);
}
server.close();
writeFileSync(join(OUT, "report.json"), JSON.stringify(report, null, 1) + "\n");
console.log(`→ ${OUT}`);
