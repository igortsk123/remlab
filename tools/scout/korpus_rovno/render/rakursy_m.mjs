// Z4439 (p15): копия r18 (Z4337): палитра меток в zadanie.json ("pal"). Z167-n31: node rakursy.mjs zadanie.json — для каждого GLB снимает кадры model-viewer (см. p4.html) в <out>/<вид>.png.
// zadanie.json: {mode, vidy:[{n,az,el,k,ty}], zadaniya:[{glb, out}]}. Ошибка модели → <out>/ERR.txt, остальные идут дальше.
import { createRequire } from 'module';
import http from 'http';
import fs from 'fs';
import path from 'path';

const require = createRequire('/home/remlab/repo/package.json');
const { chromium } = require(process.env.RAKURSY_PW || '/home/remlab/repo/node_modules/.pnpm/playwright-core@1.51.1/node_modules/playwright-core');
const here = path.dirname(new URL(import.meta.url).pathname);
const zad = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const srv = http.createServer((req, res) => {
  const u = decodeURIComponent(req.url.split('?')[0]);
  let p;
  if (u.startsWith('/glb/')) { const j = zad.zadaniya[parseInt(u.slice(5), 10)]; p = j && j.glb; } else p = path.join(here, u);
  if (!p || !fs.existsSync(p) || (!u.startsWith('/glb/') && !p.startsWith(here))) { res.statusCode = 404; res.end(); return; }
  res.setHeader('Content-Type', p.endsWith('.html') ? 'text/html' : p.endsWith('.glb') ? 'model/gltf-binary' : 'application/octet-stream');
  fs.createReadStream(p).pipe(res);
});
await new Promise((r) => srv.listen(0, '127.0.0.1', r));
const port = srv.address().port;
const ARGS = process.env.RAKURSY_ARGS ? process.env.RAKURSY_ARGS.split(' ').filter(Boolean) : ['--use-angle=swiftshader', '--use-gl=angle', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--enable-webgl'];
const br = await chromium.launch({ args: ARGS });
let bad = 0;
for (let i = 0; i < zad.zadaniya.length; i++) {
  const j = zad.zadaniya[i];
  fs.mkdirSync(j.out, { recursive: true });
  const VW = (zad.viewport && zad.viewport.width) || 640, VH = (zad.viewport && zad.viewport.height) || 640;   // Z4439: окно кадров этапа: ПК 640×640, телефон 375×667
  const pg = await br.newPage({ viewport: { width: VW, height: VH }, deviceScaleFactor: 1 });
  pg.on('pageerror', (e) => console.log('pageerror', String(e).slice(0, 200)));
  try {
    await pg.goto(`http://127.0.0.1:${port}/p4m.html?met=${encodeURIComponent(j.met)}&src=${encodeURIComponent('/glb/' + i)}&pal=${encodeURIComponent(zad.pal)}&w=${VW}&h=${VH}&mode=${zad.mode}`);
    await pg.waitForFunction('window.__gotovo || window.__oshibka', null, { timeout: 150000 });
    const er = await pg.evaluate('window.__oshibka || null');
    if (er) throw new Error(er);
    const rd = await pg.evaluate('window.__renderer ? window.__renderer() : "?"');
    fs.writeFileSync(j.out + '/render.json', JSON.stringify({ renderer: rd, args: ARGS.join(' ') }));
    for (const v of (j.vidy || zad.vidy)) {
      await pg.evaluate((vv) => window.__vid(vv), v);
      await pg.screenshot({ path: `${j.out}/${v.n}.png`, omitBackground: true, clip: { x: 0, y: 0, width: VW, height: VH } });
    }
    console.log('ok', j.out);
  } catch (e) {
    bad++;
    fs.writeFileSync(`${j.out}/ERR.txt`, String(e).slice(0, 300));
    console.log('ОШИБКА', j.out, String(e).slice(0, 120));
  }
  await pg.close();
}
await br.close();
srv.close();
process.exit(bad ? 1 : 0);
