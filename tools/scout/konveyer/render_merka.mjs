// Z167-n8: кадры МЕРКИ приёмки упаковки (не показ): одни и те же камеры у эталона и вариантов. Запуск: node render_merka.mjs <spec.json>
// spec = { dir: папка с model-viewer.min.js и всеми glb, out: папка кадров, ref: тег эталона, models: {тег: имя_файла_в_dir},
//          views: [{name, theta, phi, size}], fov: 25, meshopt: адрес декодера }
// Камера берётся ОДИН раз у эталона (центр рамки и габариты) и ставится всем остальным: упрощение чуть двигает рамку, а «автокамера» сдвинула бы кадр и испортила IoU/SSIM.
// Пишет <out>/<тег>__<вид>.png (прозрачный фон: маска предмета = alpha) и <out>/render.json {камера, готово, ошибки}. Свет — как у страницы (нейтральный, exposure 1, тень 0).
import { createRequire } from 'module';
import http from 'http';
import fs from 'fs';
import path from 'path';

// пути рендера — настройки среды (cpu1 по умолчанию): MERKA_REQUIRE_BASE — любой файл в папке с node_modules, MERKA_PLAYWRIGHT — пакет playwright
const require = createRequire(process.env.MERKA_REQUIRE_BASE || '/home/remlab/r10/node/modules/x.js');
const { chromium } = require(process.env.MERKA_PLAYWRIGHT || '/home/remlab/repo/node_modules/.pnpm/playwright@1.51.1/node_modules/playwright');
const spec = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
fs.mkdirSync(spec.out, { recursive: true });
const dir = path.resolve(spec.dir);
const fov = spec.fov || 25;
const srv = http.createServer((req, res) => {
  const f = path.join(dir, decodeURIComponent(req.url.split('?')[0]));
  if (!f.startsWith(dir) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { res.writeHead(404); res.end(); return; }
  const t = f.endsWith('.js') ? 'text/javascript' : f.endsWith('.glb') ? 'model/gltf-binary' : f.endsWith('.html') ? 'text/html' : 'application/octet-stream';
  res.writeHead(200, { 'Content-Type': t, 'Content-Length': fs.statSync(f).size });
  fs.createReadStream(f).pipe(res);
});
await new Promise((r) => srv.listen(0, '127.0.0.1', r));
const port = srv.address().port;
fs.writeFileSync(path.join(dir, 'k.html'), '<!doctype html><meta charset=utf-8><body style="margin:0;background:transparent"><script type="module" src="model-viewer.min.js"></script><div id=w></div></body>');
const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const info = { kamera: null, gotovo: [], oshibki: [] };
const tags = [spec.ref, ...Object.keys(spec.models).filter((t) => t !== spec.ref)];
const maxSize = Math.max(...spec.views.map((v) => v.size || 1024));
for (const tag of tags) {
  const page = await browser.newPage({ viewport: { width: maxSize, height: maxSize }, deviceScaleFactor: 1 });
  page.on('console', (m) => { if (process.env.MERKA_LOG) console.log('console', m.type(), m.text().slice(0, 200)); });
  page.on('pageerror', (e) => { if (process.env.MERKA_LOG) console.log('pageerror', String(e).slice(0, 200)); });
  try {
    await page.goto(`http://127.0.0.1:${port}/k.html`, { waitUntil: 'load' });
    await page.evaluate(([f, mo, fv, op, op2]) => {
      customElements.whenDefined('model-viewer').then((c) => { c.meshoptDecoderLocation = mo; });
      const mv = document.createElement('model-viewer');
      mv.setAttribute('src', f);
      if (!op2) mv.setAttribute('environment-image', 'neutral');
      mv.setAttribute('exposure', '1');
      mv.setAttribute('shadow-intensity', '0');
      mv.setAttribute('interaction-prompt', 'none');
      mv.setAttribute('field-of-view', fv + 'deg');
      mv.setAttribute('min-field-of-view', fv + 'deg');
      mv.setAttribute('max-field-of-view', fv + 'deg');
      mv.style.cssText = 'width:1024px;height:1024px;display:block;background:' + (op ? '#808080' : 'transparent');
      document.getElementById('w').appendChild(mv);
    }, [spec.models[tag], spec.meshopt || 'https://cdn.jsdelivr.net/npm/meshoptimizer@0.20.0/meshopt_decoder.js', fov, !!spec.opaque, !!spec.noenv]);
    const ok = await page.evaluate(() => new Promise((res) => {
      const mv = document.querySelector('model-viewer');
      if (mv.loaded) return res(true);
      mv.addEventListener('load', () => res(true), { once: true });
      mv.addEventListener('error', () => res(false), { once: true });
      setTimeout(() => res(false), 120000);
    }));
    if (!ok) { info.oshibki.push(`${tag}: не загрузилась`); await page.close(); continue; }
    if (tag === spec.ref) {
      info.kamera = await page.evaluate((fv) => {
        const mv = document.querySelector('model-viewer');
        const d = mv.getDimensions(), c = mv.getBoundingBoxCenter();
        const diag = Math.hypot(d.x, d.y, d.z);
        return { centr: [c.x, c.y, c.z], razmery: [d.x, d.y, d.z], radius: diag / 2 / Math.sin((fv / 2) * Math.PI / 180) * 0.98 };
      }, fov);
    }
    const K = info.kamera;
    for (const v of spec.views) {
      const size = v.size || 1024;
      await page.evaluate(([v, K, size, auto]) => {
        const mv = document.querySelector('model-viewer');
        mv.style.width = size + 'px'; mv.style.height = size + 'px';
        if (!auto) mv.cameraTarget = `${K.centr[0]}m ${K.centr[1]}m ${K.centr[2]}m`;
        mv.cameraOrbit = auto ? `${v.theta}deg ${v.phi}deg auto` : `${v.theta}deg ${v.phi}deg ${K.radius}m`;
        mv.jumpCameraToGoal();
      }, [v, K, size, !!spec.auto]);
      await page.waitForTimeout(spec.settle_ms || 1500);
      await page.locator('model-viewer').screenshot({ path: `${spec.out}/${tag}__${v.name}.png`, timeout: 120000, animations: 'disabled', omitBackground: !spec.opaque });
      if (process.env.MERKA_LOG) console.log('vid', v.name, JSON.stringify(await page.evaluate(() => { const mv = document.querySelector('model-viewer'); return { vis: mv.modelIsVisible, orbit: String(mv.getCameraOrbit()), tgt: String(mv.getCameraTarget()), fov: mv.getFieldOfView(), dim: mv.getDimensions(), cw: mv.shadowRoot.querySelector('canvas').width }; })));
      info.gotovo.push(`${tag}__${v.name}`);
    }
  } catch (e) { info.oshibki.push(`${tag}: ${String(e).slice(0, 200)}`); }
  await page.close();
}
await browser.close();
srv.close();
fs.writeFileSync(path.join(spec.out, 'render.json'), JSON.stringify(info, null, 1));
console.log('кадров', info.gotovo.length, 'ошибок', info.oshibki.length);
process.exit(info.oshibki.length ? 1 : 0);
