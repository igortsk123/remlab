// Кадры страницы шага 08 (T-20261123-26/1; перенесено из render14.js р.4, тот был временным).
// Запуск: node tools/assets/render_frames.js <spec.json>. Все числа (камера, свет, размер, ожидание, адреса библиотек) — в spec.json,
// который собирает tools/assets/frames_stage.py из data/flat3d/material-recipes.json#frame_render; в коде чисел условий съёмки нет.
//   spec = { out, orbit, light:{environment_image, exposure, shadow_intensity}, viewer:{width,height,settle_ms,load_timeout_s},
//            libs:{model_viewer, meshopt_decoder}, chromium_args, views:[{tag, glb, transparent}] }
// Пишет <out>/<tag>.png (transparent → без фона: маска предмета = alpha) и <out>/render.json {tags_ok, tags_failed, notes}. Код возврата 0, если нарисованы все виды.
// Один просмотрщик на вид, одно освещение у всех; не загрузилось за load_timeout_s пачкой — перерисовать по одному.
const fs = require('fs');

function chromiumOf() {
  for (const name of ['@playwright/test', 'playwright', 'playwright-core']) {
    try { return require(name).chromium; } catch (e) { /* пробуем следующий */ }
  }
  throw new Error('нет пакета playwright (pnpm install)');
}

async function shoot(chromium, spec, views, notes) {
  const { viewer, light, libs } = spec;
  const browser = await chromium.launch({ args: spec.chromium_args });
  try {
    const ctx = await browser.newContext({ viewport: { width: viewer.width * views.length, height: viewer.height } });
    const page = await ctx.newPage();
    const files = Object.fromEntries(views.map((v) => [v.tag, v.glb]));
    let html = '';
    page.on('console', (m) => { if (m.type() === 'error') notes.push('console.error: ' + m.text().slice(0, 160)); });
    await page.route('https://models.local/**', (route) => {
      const pn = new URL(route.request().url()).pathname.slice(1);
      if (pn === 'index.html') return route.fulfill({ status: 200, contentType: 'text/html', body: html });
      const tag = pn.replace('.glb', '');
      if (!files[tag]) return route.abort();
      return route.fulfill({ path: files[tag], headers: { 'access-control-allow-origin': '*', 'content-type': 'model/gltf-binary' } });
    });
    const bg = (v) => (v.transparent ? 'transparent' : '#fff');
    const mvs = views.map((v) => `<model-viewer id="mv-${v.tag}" src="https://models.local/${v.tag}.glb" environment-image="${light.environment_image}" exposure="${light.exposure}" shadow-intensity="${light.shadow_intensity}" camera-orbit="${spec.orbit}" interaction-prompt="none" style="width:${viewer.width}px;height:${viewer.height}px;background:${bg(v)};--poster-color:${bg(v)}"></model-viewer>`).join('');
    html = `<html><head><script type="module" src="${libs.model_viewer}"></script><script>customElements.whenDefined("model-viewer").then(c=>{c.meshoptDecoderLocation="${libs.meshopt_decoder}"});</script></head><body style="margin:0;background:transparent;display:flex;flex-wrap:wrap">${mvs}</body></html>`;
    await page.goto('https://models.local/index.html', { waitUntil: 'domcontentloaded' });
    const loaded = await page.waitForFunction((n) => { const a = [...document.querySelectorAll('model-viewer')]; return a.length === n && a.every((m) => m.loaded); }, views.length, { timeout: viewer.load_timeout_s * 1000 }).then(() => true, () => false);
    if (!loaded) { notes.push(`не загрузилось за ${viewer.load_timeout_s} с: ${views.map((v) => v.tag).join(',')}`); return []; }
    await page.evaluate((o) => document.querySelectorAll('model-viewer').forEach((m) => { m.cameraOrbit = o; if (m.jumpCameraToGoal) m.jumpCameraToGoal(); }), spec.orbit);
    await page.waitForTimeout(viewer.settle_ms);
    const done = [];
    for (const v of views) {
      await page.locator(`#mv-${v.tag}`).screenshot({ path: `${spec.out}/${v.tag}.png`, omitBackground: !!v.transparent });
      done.push(v.tag);
    }
    return done;
  } finally {
    await browser.close();
  }
}

(async () => {
  const spec = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  fs.mkdirSync(spec.out, { recursive: true });
  const chromium = chromiumOf();
  const notes = [];
  let ok = [];
  try { ok = await shoot(chromium, spec, spec.views, notes); } catch (e) { notes.push('пачка упала: ' + String(e).slice(0, 200)); }
  for (const v of spec.views.filter((x) => !ok.includes(x.tag))) {            // не вышло пачкой — по одному
    try { ok = ok.concat(await shoot(chromium, spec, [v], notes)); } catch (e) { notes.push(`${v.tag}: ${String(e).slice(0, 200)}`); }
  }
  const failed = spec.views.map((v) => v.tag).filter((t) => !ok.includes(t));
  fs.writeFileSync(`${spec.out}/render.json`, JSON.stringify({ tags_ok: ok, tags_failed: failed, notes }, null, 1));
  console.log(failed.length ? `не нарисованы: ${failed.join(',')}` : `ok ${ok.join(',')}`);
  process.exit(failed.length ? 1 : 0);
})();
