// T-try-E8 (29.11, живая проверка директора): у задания пути Этажей («только стены, мебели нет», `conveyor.walls_only`) тур не должен висеть на «Подбираем мебель…»
// с крутилкой — вместо неё тихая строка «Без мебели» / «No furniture» и опрос версии стоит. Старый путь пробы (подбор мебели идёт, флага `neural_plan_v1` нет)
// и /demo — как было. БЕСПЛАТНО: страница — index.html этой копии с настоящей обвязкой тура (`lib/trial/tour-page.ts:injectTour`), данные — фикстуры
// `tests/fixtures/trial-tour-empty.json` (комнаты pending), общие файлы витрины (движок, меши) — прод `/demo/`; ни одного платного вызова, `/api` — заглушки.
//   node tools/ops/demo-walk/trial-nofurn-check.cjs <WxH> <новая папка> [ru|en] [walls,old,furnished,demo]
//   walls     — путь Этажей: флаг neural_plan_v1 в trial.flags, у комнат pending → «Без мебели», крутилок нет, опрос стоит      (ГОДНО: spinners 0, текст есть, polls ≤ 1)
//   old       — старый путь: тот же pending, флага нет → «Подбираем мебель…» с крутилкой, опрос идёт                              (ГОДНО: spinners > 0, polls ≥ 2)
//   furnished — путь Этажей, но у вариантов есть предметы (мебель пошла) → «Без мебели» не рисуем                                    (ГОДНО: текста «Без мебели» нет)
//   demo      — /demo: эта же страница без данных пробы (D.trial нет) — мебель и плашки как были                                    (ГОДНО: нет «Без мебели», нет «Подбираем мебель»)
const fs = require('fs'), path = require('path');
const ROOT = path.join(__dirname, '../../..');
const NM = fs.realpathSync(path.join(ROOT, 'node_modules'));
const pick = name => NM + '/.pnpm/' + fs.readdirSync(NM + '/.pnpm').find(d => d.startsWith(name + '@')) + '/node_modules/' + name;
const pw = require(pick('playwright-core'));
const esbuild = require(pick('esbuild'));
const PAGE = process.env.PAGE || path.join(ROOT, 'tools/scout/flat215-demo/index.html');
const ORIGIN = 'https://remont-lab.online';
const ID = 'E8nofurnE8nofurnE8nof0';              // 22 знака — формат TOKEN_RE
const TOUR = `/try/${ID}/tour/`;
const [W, H] = (process.argv[2] || '375x667').split('x').map(Number);
const OUT = process.argv[3]; fs.mkdirSync(OUT, { recursive: true });
const LANG = process.argv[4] || 'ru';
const CASES = (process.argv[5] || 'walls,old,furnished,demo').split(',');
const PHONE = W <= 700;
const res = [];

function loadInject() {
  const out = esbuild.buildSync({ entryPoints: [path.join(ROOT, 'lib/trial/tour-page.ts')], bundle: true, platform: 'node', format: 'cjs',
    write: false, tsconfig: path.join(ROOT, 'tsconfig.json'), logLevel: 'error' });
  const m = { exports: {} };
  new Function('module', 'exports', 'require', out.outputFiles[0].text)(m, m.exports, require);
  return m.exports;
}
const TP = loadInject();
const EMPTY = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/trial-tour-empty.json'), 'utf8'));
const FURN = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/trial-tour-furnished.json'), 'utf8'));

function data(kind) {
  const d = JSON.parse(JSON.stringify(kind === 'furnished' ? FURN : EMPTY));
  d.trial = Object.assign({}, d.trial, { job_id: ID, scale: 'not_verified', complete: false });
  if (kind === 'walls' || kind === 'furnished') d.trial.flags = ['neural_plan_v1'];       // путь Этажей: флаг результата (`plan_to_result.py`) → `trial.flags`
  return d;
}

async function open(b, kind) {
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: PHONE ? 2 : 1, isMobile: PHONE, hasTouch: PHONE, locale: LANG === 'en' ? 'en-GB' : 'ru-RU' });
  const p = await ctx.newPage();
  p.log = []; p.versionPolls = 0;
  p.on('console', m => { if (m.type() === 'error') p.log.push('error: ' + m.text().slice(0, 240)); });
  p.on('pageerror', e => p.log.push('pageerror: ' + String(e).slice(0, 300)));
  const local = fs.readFileSync(PAGE, 'utf8');
  if (kind === 'demo') {
    await p.route(u => u.origin === ORIGIN && (u.pathname === '/demo/' || u.pathname === '/demo' || u.pathname === '/demo/index.html'), r => r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: local }));
    await p.route(/\/api\/events/, r => r.fulfill({ status: 204, body: '' }));
    await p.goto(ORIGIN + `/demo/?quiz=0&lang=${LANG}`, { waitUntil: 'load', timeout: 120000 });
    await p.waitForFunction("typeof D!=='undefined'&&!!D&&typeof allVariants==='function'&&allVariants().length>0", null, { timeout: 90000 });
    await p.waitForTimeout(2500);
    return p;
  }
  const html = TP.injectTour(local, ID, 0);
  const d = data(kind);
  await p.route(u => u.origin === ORIGIN && u.pathname.startsWith(TOUR), async r => {
    const rel = new URL(r.request().url()).pathname.slice(TOUR.length);
    if (rel === '' || rel === 'index.html') return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: html });
    if (rel === 'demo-data.json') return r.fulfill({ status: 200, contentType: 'application/json', headers: { etag: '"v1"' }, body: JSON.stringify(d) });
    if (rel === 'version.json') { p.versionPolls++; return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ version: 0, bundle: 1, rebuild: null, rebuildError: null }) }); }
    const f = await r.fetch({ url: ORIGIN + '/demo/' + rel + new URL(r.request().url()).search });
    return r.fulfill({ response: f });
  });
  await p.route(/\/api\/events/, r => r.fulfill({ status: 204, body: '' }));
  await p.route(u => u.origin === ORIGIN && u.pathname.startsWith('/api/'), r => r.fulfill({ status: 403, contentType: 'application/json', body: JSON.stringify({ ok: false, code: 'probe' }) }));
  await p.goto(ORIGIN + TOUR + `?quiz=0&live=force&lang=${LANG}`, { waitUntil: 'load', timeout: 120000 });
  await p.waitForFunction("typeof D!=='undefined'&&!!D&&!!D.trial&&typeof allVariants==='function'&&allVariants().length>0", null, { timeout: 90000 });
  await p.waitForTimeout(2000);
  return p;
}

// видимые крутилки и нужные слова на странице
const probe = p => p.evaluate(() => {
  const vis = e => !!(e && e.offsetParent !== null && e.getBoundingClientRect().height > 0);
  const spin = [...document.querySelectorAll('.tr-spin')].filter(vis).length;
  const txt = document.body.innerText;
  return { spinners: spin, pendingRu: /Подбираем мебель/.test(txt), pendingEn: /Choosing furniture/.test(txt), noFurnRu: /Без мебели/.test(txt), noFurnEn: /No furniture/.test(txt),
    outcomes: [...new Set([...document.querySelectorAll('[data-outcome]')].map(e => e.getAttribute('data-outcome')))], pendingCards: document.querySelectorAll('[data-pending]').length,
    refusedCards: document.querySelectorAll('[data-refused]').length };
});

(async () => {
  const b = await pw.chromium.launch({ headless: true, args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  for (const kind of CASES) {
    const p = await open(b, kind);
    const tag = `${kind}-${LANG}-${W}x${H}`;
    await p.screenshot({ path: `${OUT}/${tag}-home.png`, fullPage: true, timeout: 120000 });
    const home = await probe(p);
    // комната: карточка «Откройте, покажем в 3D» → окно просмотра (3D комнаты без мебели) — крутилки и там быть не должно
    const open3d = kind === 'walls' || kind === 'old'; const opened = !open3d ? 'skip' : await p.evaluate(() => { try { const i = allVariants().findIndex(v => roomIdOf(v) === 'living'); if (i < 0) return false; vwOpenVariant(i); return true; } catch (e) { return String(e); } });
    await p.waitForTimeout(open3d ? 7000 : 500);
    if (open3d) await p.screenshot({ path: `${OUT}/${tag}-room.png`, timeout: 120000 });
    const room = await probe(p);
    const v0 = p.versionPolls; await p.waitForTimeout(12000); const polls = p.versionPolls - v0;     // опрос версии раз в 5 с, пока есть «подбирается»
    const r = { kind, lang: LANG, size: `${W}x${H}`, home, room, opened, versionPollsIn12s: polls, log: p.log.slice(0, 6) };
    const txtNo = LANG === 'en' ? 'noFurnEn' : 'noFurnRu', txtPend = LANG === 'en' ? 'pendingEn' : 'pendingRu';
    if (kind === 'walls') r.ok = home.spinners === 0 && room.spinners === 0 && home[txtNo] && !home[txtPend] && !room[txtPend] && home.pendingCards === 0 && polls <= 1;
    if (kind === 'old') r.ok = home.spinners > 0 && home[txtPend] && !home[txtNo] && polls >= 2;
    if (kind === 'furnished') r.ok = !home[txtNo] && !room[txtNo] && home.spinners === 0;
    if (kind === 'demo') r.ok = !home[txtNo] && !home[txtPend] && !room[txtNo] && !room[txtPend];
    res.push(r);
    console.log(JSON.stringify(r));
    await p.context().close();
  }
  await b.close();
  fs.writeFileSync(`${OUT}/result-${LANG}-${W}x${H}.json`, JSON.stringify(res, null, 1));
  console.log('ИТОГ:', res.every(r => r.ok) ? 'всё ок' : 'ЕСТЬ ОШИБКИ');
  process.exit(res.every(r => r.ok) ? 0 : 1);
})().catch(e => { console.error('FATAL', e); process.exit(2); });
