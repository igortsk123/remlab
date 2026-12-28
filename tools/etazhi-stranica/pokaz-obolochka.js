'use strict';
const T = window.POKAZ_I18N;
const $ = id => document.getElementById(id);
const q = new URLSearchParams(location.search);
// Щипок не приближает саму страницу (владелец TG 6085–6089: «после увеличения не возвращается обратно»): iOS не слушает `user-scalable=no`, и страница
// оставалась увеличенной, а над шторкой (`touch-action:none`) щипком её не вернуть. Увеличиваем только чертёж и фото — своими «+/−» и щипком в них;
// та же защита у страницы тура внутри (`__noZoom` в flat215-demo). Если страница уже увеличена — `maximum-scale=1` возвращает масштаб 1.
(() => {
  const o = {passive: false}, s = e => e.preventDefault();
  for (const n of ['gesturestart', 'gesturechange', 'gestureend']) document.addEventListener(n, s, o);
  document.addEventListener('touchmove', e => { if ((e.touches && e.touches.length > 1) || (typeof e.scale === 'number' && e.scale !== 1)) e.preventDefault(); }, o);
  const m = document.querySelector('meta[name=viewport]');
  if (m && !/maximum-scale/.test(m.content)) m.content += ',maximum-scale=1';
})();
// данные только с этого же адреса: чужой JSON по параметру не берём
const rel = (name, dflt) => { const v = q.get(name); return v && /^[\w./-]+\.json$/.test(v) && !v.startsWith('/') && !v.includes('..') ? v : dflt; };
// Боевой тур /try (POKAZ_PROD ставит сервер): данные присылает сама страница тура внутри, pokaz.json нет.
const PROD = window.POKAZ_PROD || null;
// Ветка показа (классифайды и др.): исключения от основной страницы — список в pokaz-vetki.json, сборка кладёт его в window.POKAZ_VETKA; каждое = класс vk-<имя> на <html>, правило — в pokaz.css.
const VETKA = window.POKAZ_VETKA || {imya: '', isklyucheniya: {}};
for (const k of Object.keys(VETKA.isklyucheniya)) if (VETKA.isklyucheniya[k] === true) document.documentElement.classList.add('vk-' + k.replace(/_/g, '-'));
const LANG_KEY = 'remlab-lang';   // тот же ключ, что у страниц загрузки: выбранный там язык действует и здесь
function vybran() { try { return localStorage.getItem(LANG_KEY); } catch (e) { return null; } }
// язык: ?lang= важнее; боевой тур — дальше ручной выбор, потом язык телефона (его читает сервер); показ — язык телефона или браузера (владелец TG 3329)
const poBrauzeru = () => /^ru/i.test((navigator.languages && navigator.languages[0]) || navigator.language || '') ? 'ru' : 'en';
function yazykPriOtkrytii() { const a = q.get('lang'); if (a === 'ru' || a === 'en') return a; return PROD ? vybran() || PROD.lang : poBrauzeru(); }
// Вкладка при открытии (владелец TG 5728/5716): ?vkladka= — его пишет сама страница при переключении, поэтому обновление оставляет на той же
// вкладке; прежний ?vid= читаем так же; ссылка без вкладки — всегда «Фото» (прежнее «Интерьер» по умолчанию отменено)
const VKLADKI = ['foto', 'interyer', 'plan', 'tur'];
function nachalnaya() { const v = q.get('vkladka') || q.get('vid'); return VKLADKI.includes(v) ? v : q.has('quiz') ? 'interyer' : 'foto'; }   // ссылка покупателя (?quiz=1) открывается сразу на 3D, где идёт опрос о стиле
const S = {lang: yazykPriOtkrytii() === 'en' ? 'en' : 'ru', tab: nachalnaya(), room: 0, shot: 0, sub: 'items', zam: {}, otd: {}, gruppy: [], ekran: !PROD && q.get('ekran') === 'rezultat' ? 'rezultat' : '3d'};
let gotovo = false;
let D, K;   // pokaz.json: квартира и товары в одном файле (пишет c1, здесь только читаем)
if (PROD && !q.get('lang') && S.lang !== PROD.lang) { const u = new URL(location.href); u.searchParams.set('lang', S.lang); history.replaceState(null, '', u); }

function el(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) if (v != null) { if (k === 'text') n.textContent = v; else if (k.startsWith('on')) n[k] = v; else n.setAttribute(k, v); }
  n.append(...kids.filter(Boolean));
  return n;
}
const t = k => T[S.lang][k];
const L = (o, k) => (S.lang === 'en' && o[k + '_en']) || o[k + '_ru'] || o[k] || '';
const vTure = () => { const w = $('d3').contentWindow; return PROD && w && typeof w.fmtCard === 'function' ? w : null; };   // деньги — как считает сама страница тура
const money = v => vTure() ? vTure().fmtCard(v) : S.lang === 'en' ? '£' + Math.round(v).toLocaleString('en-GB') : Math.round(v).toLocaleString('ru-RU') + ' ₽';
const conv = rub => PROD ? Math.round(+rub || 0) : S.lang === 'en' ? Math.round((+rub || 0) * K.fx * K.nacenka) : +rub || 0;   // как /demo EN: курс × наценка
const cost = x => conv(x.price) * (+x.sht || 1);                                                    // сумма = сумме показанных цен
const hideShops = () => (PROD || S.lang === 'en') && !!K.bez_magazinov_en;                                        // EN: название магазина не пишем (как /demo EN); ссылку даём (владелец 14.12, TG 3472)
const sum = items => items.reduce((a, x) => a + cost(x), 0);
// CENA START
// Z94 цикл 2: цены нет (в туре только коробки или он без товаров — `fmtCard` отдаёт пустую строку) — не рисуем ни «()», ни «Стоимость всего» без числа, ни «0 ₽»
const cenaTekst = (summa, fmt) => summa > 0 ? String(fmt(summa) || '') : '';
const chipTekst = (slovo, n, cena) => '⌃ ' + slovo + (n ? ` · ${n}` + (cena ? ` (${cena})` : '') : '');
// строка под названием предмета: вид · магазин · «× N» · подпись коробки («подходящего товара пока нет»)
const podpisPredmeta = (tip, shop, sht, nota) => [tip, shop, sht > 1 ? '× ' + sht : '', nota].filter(Boolean).join(' · ');
// CENA END
const cena = v => cenaTekst(v, money);
const room = () => D.komnaty[S.room];
const items = r => r.predmety || [];
const plural = n => { if (S.lang === 'en') return n === 1 ? 'item' : 'items'; const a = n % 10, b = n % 100; return a === 1 && b !== 11 ? 'позиция' : a >= 2 && a <= 4 && (b < 12 || b > 14) ? 'позиции' : 'позиций'; };
const m2 = v => (+v).toLocaleString(S.lang === 'en' ? 'en-GB' : 'ru-RU', {maximumFractionDigits: 1}) + ' ' + t('m2');
const tell = msg => $('d3').contentWindow && !$('d3').hidden && $('d3').contentWindow.postMessage(msg, location.origin);
const vStsenu = msg => gotovo && $('d3').contentWindow.postMessage(msg, location.origin);   // замены и отделка — и пока 3D скрыта вкладкой «Фото»
function zamenit3d(x) {                                    // то же в 3D; выбор помним и повторяем, если страницу 3D загрузили заново
  const m = {type: 'zamena', komnata: room().id, tip: x.tip, msid: x.msid};
  if (!m.msid) return;
  S.zam[m.komnata + '|' + m.tip] = m; vStsenu(m); menyal(m.komnata);
}
// Z177 Ж3/Ж4: «фото устарело» — слово сервера (`foto_status.rooms[]`: `stale`/`state` stale|queued|building), а не память браузера. Агент (есть `?k=`) кадр видит и с подписью;
// покупатель прежний кадр, пока комната обновляется, не видит вовсе — вместо него «Фотография обновляется после ваших изменений». Нет полей — как раньше.
const AGENT = !!(PROD && q.get('k'));
if (AGENT || q.get('o')) window.__USAGE_OFF = true;   // маяк магазина (зона З) не шлёт ничего, когда страницу открыл агент или владелец — только покупатель
// Состояния фото задаёт Е: none|queued|shooting|ready|stale|failed (решение директора 28.12, п. 7) — покупателю только `ready` актуальной версии; комнаты нет в статусе — как раньше (кадр виден)
const fotoSkryt = id => { const x = !!PROD && !AGENT && fotoSost(id); return !!x && !(x.state === 'ready' && x.stale !== true); };
const fotos = () => ((D.vidy && D.vidy.foto) || []).filter(f => f.komnata === room().id && !fotoSkryt(f.komnata));
const tabs = () => ['foto', 'interyer', 'plan', 'tur'];                                              // четыре вкладки — как в кадре владельца

function src3d(pre) {
  // боевой: тот же адрес тура с ?embed=1 (без косой перед «?», иначе переход 308); показ: соседняя папка t/
  const u = PROD ? new URL(location.pathname.replace(/\/+$/, ''), location.origin) : new URL('t/', document.baseURI), p = u.searchParams;
  if (PROD) { q.forEach((v, k) => p.set(k, v)); } else p.set('p', D.plan);
  p.set('lang', S.lang); p.set('embed', '1'); p.set('vid', !S.tab || S.tab === 'foto' ? 'interyer' : S.tab); if (D) p.set('komnata', room().id);   // «Фото» — не вид тура: тур в этом случае открываем на «Интерьере»
  if (q.get('live')) p.set('live', q.get('live'));
  if (q.get('mc')) p.set('mc', q.get('mc'));           // `?mc=0` — выключатель модели-на-устройстве, едет в страницу тура
  if (q.get('mc_ios') === '1') p.set('mc_ios', '1');   // `?mc_ios=1` — проверка кэша моделей на iPhone по ссылке (А4), едет в страницу тура
  if (pre && !PROD) p.set('pre', '1');                 // подгрузка без сцены (A4)
  return u.href;
}

// загрузка 3D: сколько загружено сообщает страница 3D; долго или не вышло — кнопка «Повторить»
let gz = {}, gzOt = 0, gzTik = 0;
// Плашка «Загружаю …» — по выбранной вкладке («интерьер» / «планировку» / «3D вид» / «фотографии», владелец TG 6074, 6268; без «N из M» — непонятно). «Своя» загрузка — этой вкладки И этой комнаты: нажали другую
// комнату или вкладку — плашка встаёт СРАЗУ, не дожидаясь ответа страницы 3D (она занята сборкой сцены и отвечает с задержкой — это и выглядело как зависание)
const GRUZ_TEKST = {foto: 'gruzim_foto', interyer: 'gruzim_interyer', plan: 'gruzim_plan', tur: 'gruzim_tur'};
const imyaFajla = u => String(u || '').split('?')[0].split('/').pop();
let turSboj = '';                      // ошибка скрипта страницы 3D до её «готова» — в карточку (Z114)
const KODY_VIDA = ['E-FOTO', 'E-FOTO-DOLGO', 'E-3D', 'E-3D-SKRIPT', 'E-3D-DOLGO'];
function oshibkaVida(kod, tekst) {     // карточка сторожа (pokaz-sloy STRAZH) поверх вида: код, шаг, браузер, WebGL, время — человек может её сфотографировать
  const P = globalThis.pokazOshibka;
  if (!P) return;
  $('photo').style.visibility = kod === 'E-FOTO' ? 'hidden' : '';   // значок «битой картинки» под карточкой не нужен
  if (!kod) return KODY_VIDA.forEach(k => P.ubrat(k));
  P({shag: kod.startsWith('E-FOTO') ? 'foto' : '3d', kod, tekst, myagko: true, mesto: document.querySelector('.view'), povtor: () => $('gpovtor').onclick()});
}

function gruzka() {
  const est = S.tab === 'foto' && !!D && fotos().length > 0;
  const fotoBeda = est && !!S.fotoBeda && S.fotoBeda === $('photo').getAttribute('src');    // снимок не пришёл (Z114): не тёмная пустота, а «не загрузилось» и «Повторить»
  const foto = est && (!$('photo').complete || fotoBeda);                                    // снимок ещё качается
  const tri = S.tab === 'tur' || S.tab === 'interyer' || S.tab === 'plan', box = $('gruz');
  const svoy = tri && gz.vid === S.tab && (S.tab === 'tur' || !gz.komnata || !D || gz.komnata === room().id);
  box.hidden = !(tri || foto) || (svoy && gz.gotovo);
  if (box.hidden) { gzOt = 0; clearTimeout(gzTik); oshibkaVida(''); return; }
  if (!gzOt) { gzOt = Date.now(); gzTik = setTimeout(gruzka, 60500); }
  const beda = (svoy && gz.oshibka) || fotoBeda, pct = svoy ? gz.pct : 0;
  // карточка ошибки с кодом (Z114): снимок не пришёл, 3D сообщило о сбое, или минута без результата — вместо плашки, с «Повторить»
  const dolgo = Date.now() - gzOt >= 60000;
  const kod = fotoBeda ? 'E-FOTO' : beda ? 'E-3D' : !dolgo ? '' : foto ? 'E-FOTO-DOLGO' : turSboj ? 'E-3D-SKRIPT' : 'E-3D-DOLGO';
  oshibkaVida(kod, fotoBeda ? 'не загрузился снимок ' + imyaFajla(S.fotoBeda) : beda ? (typeof gz.oshibka === 'string' ? gz.oshibka : 'страница 3D сообщила о сбое')
    : foto ? 'снимок не пришёл за 60 с' : turSboj || 'страница 3D не ответила за 60 с');
  if (kod) { box.hidden = true; return; }
  $('gtext').textContent = t(beda ? 'nevyshlo' : GRUZ_TEKST[S.tab] || 'gruzim');
  $('gpol').style.width = Math.max(4, pct) + '%';
  $('gpol').parentNode.style.visibility = beda ? 'hidden' : '';   // не загрузилось — полоса хода ни к чему
  $('gpovtor').textContent = t('povtor'); $('gpovtor').hidden = !beda && Date.now() - gzOt < 60000;
}

// ФОТО ПО КНОПКЕ (TG 3365/3418/3419): 📷 снимает ровно то, что на экране, — страница 3D отдаёт расстановку и камеру, заказ и
// ожидание здесь (переживают смену вкладки). Кнопки нет, пока комнату не меняли; при первом появлении — подсказка, один раз.
let sn = null;                                             // {komnata, st: hod|gotovo|oshibka, pct, eta, text, url}
const izm = {};                                            // комната → {izm, mozhno} со слов страницы 3D
const SNIMOK_KLYUCH = 'pokaz_podskazka_foto';
const snimokVkl = () => q.get('snimok') === '1' || !!K.foto_po_knopke;   // включаем, когда служба рендера принимает такой заказ
function byloPodskazano() { try { return !!localStorage.getItem(SNIMOK_KLYUCH); } catch (e) { return false; } }
function podskazkaUbrat() { S.podsk = false; $('podsk').hidden = true; }
function podskazkaMesto() {                               // над кнопкой, где бы она ни стояла (шторка ездит)
  const p = $('podsk'); if (p.hidden) return;
  const r = $('snap').getBoundingClientRect();
  let niz = Math.max(8, innerHeight - r.top + 14);
  const sered = r.left + r.width / 2, sleva = Math.max(10, Math.min(sered - p.offsetWidth / 2, innerWidth - p.offsetWidth - 10));
  // на телефоне 📷 стоит ниже ряда «комната · стиль» и подсказка над ним ложилась на этот ряд (Z28, директор 17.12): если закрывает — поднимаем над рядом,
  // а стрелку тянем линией до кнопки. На ПК 📷 в самом ряду, подсказка и так над ним — условие не срабатывает.
  const ryad = document.querySelector('.bottom'), rb = ryad && !ryad.hidden ? ryad.getBoundingClientRect() : null;
  const bokom = rb && rb.height > 0 && sleva < rb.right && sleva + p.offsetWidth > rb.left && innerHeight - niz > rb.top - 4 && innerHeight - niz - p.offsetHeight < rb.bottom + 4;
  if (bokom) niz = Math.max(8, innerHeight - rb.top + 10);
  p.classList.toggle('vyshe', !!bokom);
  p.style.setProperty('--tyaga', bokom ? Math.max(0, Math.round(r.top - (innerHeight - niz) - 16)) + 'px' : '0px');
  p.style.bottom = niz + 'px';
  p.style.left = Math.round(sleva) + 'px';
  p.style.setProperty('--strela', Math.round(Math.min(Math.max(sered - sleva, 16), p.offsetWidth - 16)) + 'px');
  requestAnimationFrame(podskazkaMesto);
}
// ЧТО КОМНАТУ МЕНЯЛИ (Z6, владелец): замена товара, отделка, правка планировки — после этого 📷 «Сделать фото» появляется; до этого кнопки нет
const menyali = {}, bazaSostava = {};
const menyal = id => { if (!id || menyali[id]) return; menyali[id] = true; if (D) snimokUi(); };
// Фото комнаты сделано (страница 3D шлёт `foto-gotovo`): «меняли» сброшено — 📷 и подсказка уходят до новой правки; нынешний состав запоминаем заново,
// чтобы следующая присылка данных не сочла его правкой (Z6, владелец: «сделал фото → 📷 снова скрыта до новой правки»)
function fotoGotovo(id) {
  if (!id) return;
  delete menyali[id];
  const k = D && D.komnaty && D.komnaty.find(r => r.id === id), p = k ? items(k).map(x => String(x.msid)).join('|') : '';
  if (p) bazaSostava[id] = p;
  if (D) snimokUi();
}
function podskazkaSnimka() {                               // подсказка над кнопкой — один раз за всё время (localStorage), дальше только по ✕/нажатию
  if (!$('snap').hidden && S.podsk == null && !byloPodskazano()) { S.podsk = true; try { localStorage.setItem(SNIMOK_KLYUCH, '1'); } catch (e) {} }
  const p = $('podsk'), byla = !p.hidden;
  p.hidden = !S.podsk || $('snap').hidden;
  $('podsktext').textContent = t('podsk');
  if (!p.hidden && !byla) requestAnimationFrame(podskazkaMesto);
}
// Z30 Ф7 «ЧТО ЕЩЁ ГРУЗИТСЯ»: страница тура сообщает, что мебель комнаты ещё ставится (`predmety` пуст, `mebel_zhdem`) и что автофото ещё делаются (`foto_zhdem`) —
// оболочка пишет это словами вместо пустоты и «предметов нет»; пропадает само, когда данные пришли (страница тура шлёт состав заново)
const fotoSost = id => { const st = K && K.foto_status, x = st && Array.isArray(st.rooms) && st.rooms.find(y => y && y.room === id); return x || null; };   // Z177: статус комнаты от сервера
const fotoObnovl = id => { const x = fotoSost(id); return !!x && (x.stale === true || x.state === 'stale' || x.state === 'queued' || x.state === 'shooting' || x.state === 'building'); };   // комната обновляется — прежний кадр устарел
const fotoBylo = id => ((D && D.vidy && D.vidy.foto) || []).some(f => f.komnata === id);   // у комнаты кадр уже был (в данных, до скрытия для покупателя)
const mebelStavitsya = r => !!r && !!r.mebel_zhdem && !items(r).length;
const zhdemChto = () => (!D ? '' : mebelStavitsya(room()) ? 'mebelstavim' : K && K.foto_zhdem ? 'fotogotovitsya' : '');
// Z87-n3 шаг 4: статус комнат тура от сервера (`foto_status`: total, ready, rooms[{room, state: ready|waiting|refused, ru, en, no_model}]) — строка хода на «Интерьере»:
// «Фото готовится… Готово 1 из 3», причина, почему фото комнаты нет, и предметы без модели (на фото их нет). Нет статуса или комнаты в нём — null (строка как раньше).
function fotoStatusTekst() {
  const st = K && K.foto_status, r = D && room(), x = st && Array.isArray(st.rooms) && r && st.rooms.find(y => y && y.room === r.id);
  if (!x) return null;
  const names = Array.isArray(x.no_model) ? x.no_model.slice(0, 8).map(String) : [];
  const nm = names.length ? ' ' + t('bezmodeli') + ' ' + names.join(', ') + '.' : '';
  const cnt = t('fotoNizM').replace('{n}', +st.ready || 0).replace('{m}', +st.total || 0);
  if (fotoObnovl(x.room) && fotoBylo(x.room)) return S.tab === 'foto' ? {st: 'hod', text: t('fotoobnovl')} : null;   // Z177 Ж3: комнату пересчитали — кадр обновляется сам, платной кнопки нет; говорим на «Фото», где кадр
  if (x.state === 'refused' || x.state === 'failed') return {st: 'oshibka', text: (S.lang === 'en' ? x.en : x.ru) || t('nofoto')};
  if (x.state === 'waiting' || x.state === 'queued' || x.state === 'shooting' || x.state === 'building') return {st: 'hod', text: t('fotogotovitsya') + ' ' + cnt + nm};
  return nm ? {st: 'hod', text: cnt + nm} : null;
}
// Z87 (25.12, живая проба): заказ фото ведёт страница 3D, а в оболочке на «Интерьере» её окно скрыто — отказ («Расстановка не принята», «Снимок сейчас сделать не получается») человек не видел,
// кнопка просто пропадала. Страница шлёт `foto-beda` с текстом отказа (пусто — новый заказ, отказ снят); пишем его в строку хода на «Интерьере» этой комнаты, 📷 рядом — повторить.
let fotoBeda = null;
const fotoBedaTekst = () => (PROD && S.tab === 'interyer' && fotoBeda && D && fotoBeda.komnata === room().id ? fotoBeda.text : '');
function fotoBedaPrinyat(d) { fotoBeda = d && d.text ? {komnata: String(d.komnata || ''), text: String(d.text).slice(0, 220)} : null; if (D) snimokUi(); }
// Z87 (23.12, владелец TG 4748): ПРАВИЛИ КОМНАТУ — ФОТО УСТАРЕЛИ. Заменили товар, отделку или расстановку (`menyali`) — вкладка «Фото» всё ещё показывает снимок до правки, а цена
// сверху уже новая. Над снимком подсказка «Фотографии устарели» + кнопка «Обновить». ПЛАТНОЕ — ТОЛЬКО ПО НАЖАТИЮ «Обновить» (`obnovitFoto`: тот же заказ, что у 📷, но и при готовом кадре).
// Уходит, когда фото сделано (`fotoGotovo` снимает «меняли»). Статус заказа (`#snimok`) занимает то же место — пока он виден, подсказки нет.
// «Обновить» заказывает тот же платный кадр, что 📷, — значит и показывается при тех же условиях (`snimokUi1`): боевой тур — комнате можно фото (`foto_mozhno` = `photo_ok` страницы) и в ней есть предметы;
// стенд — заказ снимка включён и комнате можно (`snimokVkl() && m.mozhno`). Иначе человек нажмёт кнопку, которая не сработает (сервер ответит `photo_not_allowed`, рендер — `items_missing`).
const fotoMozhno = r => PROD ? !!r.foto_mozhno && items(r).length > 0 : snimokVkl() && !!izm[r.id] && !!izm[r.id].mozhno;
function ustarelUi() {
  const b = $('ustarel'), r = D && room();
  const est = !!r && S.tab === 'foto' && fotos().length > 0 && !!menyali[r.id] && $('snimok').hidden && !fotoObnovl(r.id) && fotoMozhno(r);
  if (est) { $('ustareltext').textContent = t('ustarel'); $('obnovit').textContent = t('obnovit'); }
  b.hidden = !est;
}
function obnovitFoto() {                                    // заказ нового снимка комнаты, как 📷, — но кадр уже есть, поэтому «Фото» не открываем, а идём снимать на «Интерьер»
  podskazkaUbrat(); Sh.set(0);
  if (PROD) {
    S.tab = 'interyer'; S.snova = true; S.snap = room().id; $('scroll').scrollTop = 0; draw();
    if (gotovo) { vStsenu({type: 'foto', komnata: S.snap}); S.snap = ''; }
    return;
  }
  if (sn && sn.st === 'hod') return;
  sn = {komnata: room().id, st: 'hod'}; S.tab = 'interyer'; draw(); snimokUi();
  tell({type: 'snimok', komnata: room().id});
}
$('obnovit').onclick = obnovitFoto;
function snimokUi() { snimokUi1(); ustarelUi(); }
function snimokUi1() {
  if (PROD) {                                           // боевой тур: заказ ведёт сама страница 3D; кнопка — только после изменений в комнате, пока нет снимка и если комнате можно фото (`foto_mozhno` = `photo_ok` страницы)
    const byla = !$('snap').hidden;
    $('snap').hidden = S.tab === 'plan' || (S.tab === 'foto' && fotos().length > 0) || !items(room()).length || !menyali[room().id] || !room().foto_mozhno;
    if (byla === $('snap').hidden) Sh.layout();
    podskazkaSnimka();
    const zhdem = zhdemChto();
    const beda = zhdem ? '' : fotoBedaTekst();
    const fs = zhdem === 'mebelstavim' ? null : fotoStatusTekst();      // «ставим мебель» важнее; иначе статус комнаты (шаг 4) — вместо общего «Фото готовится…»
    $('snimok').hidden = (!zhdem && !beda && !fs) || S.tab === 'plan' || (S.tab === 'foto' && !fotos().length && !zhdem && !beda && fotoObnovl(room().id) && fotoBylo(room().id));   // кадр скрыт (покупатель) — ту же фразу уже пишет пустая вкладка
    if (fs && !beda) { $('snimok').textContent = fs.text; $('snimok').dataset.st = fs.st; }
    else if (zhdem) { $('snimok').textContent = t(zhdem); $('snimok').dataset.st = 'hod'; }
    else if (beda) { $('snimok').textContent = beda; $('snimok').dataset.st = 'oshibka'; }
    return;
  }
  if (S.tab === 'foto' && !$('empty').hidden) $('empty').textContent = t(fotoTekst());   // фото по заказу делается — вкладка «Фото» не обещает «ещё нет»
  const m = izm[room().id], est = snimokVkl() && S.tab === 'interyer' && !!m && m.izm && m.mozhno, idet = !!sn && sn.st === 'hod';
  const bylaKnopka = !$('snap').hidden;
  $('snap').hidden = !est || idet;
  if (bylaKnopka === $('snap').hidden) Sh.layout();    // кнопка появилась или ушла — высота шапки шторки другая
  podskazkaSnimka();
  $('snimok').hidden = !sn;
  if (!sn) return;
  const zhdat = sn.eta > 60 ? ' · ~' + Math.ceil(sn.eta / 60) + ' ' + t('minut') : sn.pct ? ' ' + Math.round(sn.pct) + '%' : '';
  $('snimok').textContent = sn.st === 'hod' ? (sn.text || t('snimaem')) + zhdat : sn.st === 'gotovo' ? t('gotovofoto') : (sn.text || t('nesnyalos'));
  $('snimok').dataset.st = sn.st;
}
// вместо «Фото этой комнаты ещё нет»: заказ на фото этой комнаты идёт (фотографии создаются, владелец TG 5909)
const fotoTekst = () => (PROD && fotoObnovl(room().id) ? (fotoBylo(room().id) ? 'fotoobnovl' : 'fotogotovitsya') : !PROD && sn && sn.st === 'hod' && sn.komnata === room().id ? 'fotosozd' : 'nofoto');
function pokazatSnimok() { Foto.zoom(sn.url, [{url: sn.url}], {en: S.lang === 'en'}); }
function zakazat(komnata, body) {
  const beda = j => { sn = {komnata, st: 'oshibka', text: j && (S.lang === 'en' ? j.error_en : j.error)}; snimokUi(); };
  const gotovoFoto = url => {
    sn = {komnata, st: 'gotovo', url};
    D.vidy = D.vidy || {}; D.vidy.foto = (D.vidy.foto || []).concat({komnata, src: url});   // и во вкладку «Фото» этой комнаты
    drawView();
    if (S.tab === 'interyer' && room().id === komnata) pokazatSnimok();
  };
  if (!body) return beda();
  const do_ = Date.now() + 20 * 60000;                     // холодная машина греется минуты; дольше 20 — не ждём
  const otvet = r => r.json();
  const zhdat = job => setTimeout(() => fetch('/api/job?id=' + encodeURIComponent(job), {cache: 'no-store'}).then(otvet).then(v => {
    if (v.status === 'done' && v.frames && v.frames.length) return gotovoFoto(v.frames[0].url);
    if (v.status === 'error' || (v.code && !v.status) || Date.now() > do_) return beda(v);
    const mc = v.machine || {};
    sn = {komnata, st: 'hod', pct: v.percent, eta: v.eta, text: mc.state === 'warming' || mc.state === 'fallback' ? (S.lang === 'en' ? mc.text_en : mc.text) : ''};
    snimokUi(); zhdat(job);
  }).catch(() => (Date.now() > do_ ? beda() : zhdat(job))), 2000);
  fetch('/api/render/cycles', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body)})
    .then(otvet).then(j => (j && j.job ? zhdat(j.job) : beda(j))).catch(() => beda());
}

// «ПЛАНИРОВКА»: «Показывать мебель» и «Изменить расстановку» (владелец TG 5699). Двигает и поворачивает страница 3D — на ней чертёж и
// расстановка, правила те же, что у /demo (`rsMove`, `rsRotateTo`); здесь кнопки и состояние. Страница шлёт `plan-sostav`, когда на плане
// есть что двигать, и до того кнопок нет. Выключили мебель или ушли с вкладки — правка закрывается.
const Pl = {est: false, mebel: true, pravka: false, podsk: true, nazad: false, vpered: false};
function planUi() {
  const pokaz = S.tab === 'plan' && S.ekran !== 'rezultat' && !!D && Pl.est;
  if (!pokaz || !Pl.mebel) Pl.pravka = false;
  const bylo = $('mebel').hidden;
  $('mebel').hidden = $('rasst').hidden = !pokaz;
  document.body.classList.toggle('pl-rezhim', pokaz);   // телефон: внизу только «☑ Мебель» и «Изменить расстановку», комнаты и стиля нет (владелец TG 6084)
  $('mebeltext').textContent = t('mebel'); $('mebelkr').textContent = t('mebelKr'); $('mebelgalka').checked = Pl.mebel;
  $('rasst').textContent = t(Pl.pravka ? 'gotovo' : 'rasst'); $('rasst').setAttribute('aria-pressed', String(Pl.pravka)); $('rasst').disabled = !Pl.mebel;
  $('rasstpodsk').textContent = t('rasstpodsk'); $('rasstpodsk').hidden = !(pokaz && Pl.pravka && Pl.podsk);
  const istor = pokaz && Pl.pravka;                       // «Назад» и «Вперёд»: пока правим; неактивны, когда некуда (TG 5740)
  $('nazad').hidden = $('vpered').hidden = !istor;
  for (const k of ['nazad', 'vpered']) { $(k).lastChild.textContent = t(k); $(k).setAttribute('aria-label', t(k)); $(k).title = t(k); $(k).disabled = !Pl[k]; }
  if (!pokaz) $('izmtost').hidden = true;
  tell({type: 'plan-mebel', mebel: Pl.mebel, pravka: Pl.pravka});
  if (bylo !== $('mebel').hidden) Sh.layout();
}
$('mebelgalka').onchange = e => { Pl.mebel = e.target.checked; planUi(); };
$('rasst').onclick = () => { Pl.pravka = !Pl.pravka; Pl.podsk = true; planUi(); };
$('nazad').onclick = () => tell({type: 'plan-istoriya-do', dir: -1});
$('vpered').onclick = () => tell({type: 'plan-istoriya-do', dir: 1});
// ПК: Ctrl+Z — назад, Ctrl+Shift+Z (Ctrl+Y) — вперёд, когда фокус в оболочке; внутри плана то же ловит сам слой
addEventListener('keydown', e => {
  if (!Pl.pravka || !(e.ctrlKey || e.metaKey) || e.altKey) return;
  const k = String(e.key).toLowerCase();
  if (k !== 'z' && k !== 'y' && k !== 'я' && k !== 'н') return;
  e.preventDefault(); tell({type: 'plan-istoriya-do', dir: k === 'y' || k === 'н' || e.shiftKey ? 1 : -1});
});
// «Готово» после правок: сообщение на 2,5 с и кнопка в 3D — в комнату, где изменено больше всего предметов (TG 5742)
let izmT = 0, izmKom = null;
function izmPokazat(d) {
  menyal(d.komnata);                                       // правка планировки — комнату меняли (Z6)
  if (S.tab !== 'plan' || S.ekran === 'rezultat' || !D) return;
  izmKom = d.komnata; $('izmtext').textContent = t('izm'); $('izm3d').textContent = t('izm3d'); $('izmtost').hidden = false;
  clearTimeout(izmT); izmT = setTimeout(() => { $('izmtost').hidden = true; }, 2500);
}
$('izm3d').onclick = () => {
  clearTimeout(izmT); $('izmtost').hidden = true;
  const i = D.komnaty.findIndex(k => k.id === izmKom);
  if (i >= 0) S.room = i;
  S.tab = 'tur'; S.shot = 0; S.snova = true; $('scroll').scrollTop = 0; draw();
};

// Смена вида в 3D — ПОСЛЕ отрисовки нажатия (владелец TG 6074: «нажал — сразу переход, а не ждать загрузки»). Страница 3D живёт в одном потоке с оболочкой:
// её сборка сцены занимает его на секунды, и пока она шла, вкладка и «Загружаем…» не рисовались. Теперь оболочка рисуется первой (кадр + короткая пауза), потом уходит `vid`.
let vidKd = 0, vidSnova = false;
function vidSkazat() {
  vidSnova = vidSnova || !!S.snova;
  if (vidKd) return;                                     // уже ждёт отрисовки: уйдёт последнее состояние
  vidKd = requestAnimationFrame(() => setTimeout(() => {
    vidKd = 0; const snova = vidSnova; vidSnova = false;
    if (S.tab === 'foto' || S.ekran === 'rezultat' || !D) return;
    tell({type: 'vid', vid: S.tab, komnata: room().id, snova});
  }, 30));
}
// ФОТО ГРУЗЯТСЯ ПО ОЧЕРЕДИ (владелец TG 6268): после обновления страницы остальные снимки докачиваем по одному и вполсилы, пока человек смотрит текущий; выбранная комната — первая
// (её снимки раньше других), следующий не стартует, пока не пришёл предыдущий, — канал и поток не забиваются разом
const fotoPolucheny = new Set();
let fotoDT = 0;
function fotoDalshe() {
  clearTimeout(fotoDT);
  if (!D || !$('photo').complete) return;                 // текущий снимок ещё качается — он первый, остальные после него
  const u = [...fotos(), ...vseFoto()].map(f => f.src).find(s => s && !fotoPolucheny.has(s));
  if (!u) return;
  const im = new Image(); im.decoding = 'async'; im.fetchPriority = 'low';
  im.onload = im.onerror = () => { fotoPolucheny.add(u); fotoDT = setTimeout(fotoDalshe, 250); };
  im.src = u;
}
function drawView() {
  const foto = S.tab === 'foto', list = foto ? fotos() : [];
  const img = $('photo'), pan = $('pan'), fr = $('d3'), no = $('empty');
  const bylSkryt = pan.hidden;
  const fon = foto && fr.classList.contains('pred');   // рамка грузится в фоне под «Фото» — в разметке, но невидима (predzagruzka)
  fr.classList.toggle('pred', fon);
  pan.hidden = !(foto && list.length); fr.hidden = foto && !fon; no.hidden = foto ? !!list.length : true;
  no.textContent = t(foto ? fotoTekst() : 'zhdem');
  if (list.length) {
    S.shot = (S.shot + list.length) % list.length; const src = list[S.shot].src; img.alt = L(room(), 'title');
    if (img.getAttribute('src') !== src) { img.onload = () => { S.fotoBeda = ''; seredina(); gruzka(); fotoDalshe(); }; img.onerror = () => { S.fotoBeda = src; gruzka(); }; img.src = src; } else if (bylSkryt) requestAnimationFrame(seredina);
  }
  if (!foto) {                        // страницу 3D грузим один раз на язык, дальше говорим с ней сообщениями
    if (fr.dataset.lang !== S.lang) { fr.dataset.lang = S.lang; fr.src = src3d(); gotovo = false; gz = {}; gzOt = 0; }
    else if (fr.dataset.pred === '1' && stsenaMertva(fr)) { fr.dataset.pred = ''; fr.src = src3d(); gotovo = false; gz = {}; gzOt = 0; }   // в фоне сцена не поднялась — открыли «Интерьер»: грузим заново, уже на виду
    else vidSkazat();
    fr.dataset.pred = '';
    S.snova = false;
  }
  if (foto) { predSoon(); fotoDalshe(); }
  snimokUi();
  $('prev').hidden = $('next').hidden = !foto || vseFoto().length < 2;   // стрелки листают только снимки
  gruzka();
  planUi();
  Sh.layout();                        // кнопка фото появилась или ушла — высота шапки шторки другая
}

// ПРЕДЗАГРУЗКА (владелец TG 5708): пока человек смотрит «Фото», страницу тура с «Интерьером» качаем в фоне — рамка стоит на своём месте, но
// невидима (`.pred`), поэтому сцена строится в настоящем размере; нажали «Интерьер» — сцена уже готова (дальше — сообщениями, как всегда).
// Начинаем, когда первое фото показано и прошла пауза (фото не мешаем); не начинаем при «экономии трафика» и медленной сети (2g).
// Боевой тур (`PROD`) не трогаем: там страница тура — и есть экран.
// ПОДГРУЗКА БЕЗ СЦЕНЫ (A4, владелец TG 6074/6081; прежняя предзагрузка со сценой выключена 16.12 — TG 5968/5969/5971: второй скрытый видеоконтекст, «Заменить» не открывало окно,
// на iPhone «Интерьер» не нажимался и сцена была тёмной). Теперь рамка под «Фото» грузится с `pre=1`: страница тура берёт данные, движок и качает модели комнат
// (гостиная → спальня → детская → остальные, Cache API по хешу модели), а сцену не строит — видеоконтекста нет. «Интерьер»/«3D вид» — то же окно: приходит `vid`, сцена строится из уже лежащих файлов.
const PRED_VKL = true;
let predT = 0, predOtkaz = false;
// сцена страницы тура выключена (нет WebGL, программный рендер, медленный кадр) — у той же папки, читаем её признак `nolive` на холсте
function stsenaMertva(fr) {
  try { const sh = fr.contentDocument && fr.contentDocument.getElementById('shot'); return !!sh && sh.classList.contains('nolive'); } catch (e) { return false; }
}
function predSoon() {   // WebGL-контекст здесь не создаём вовсе: страница с `pre=1` сцену не строит
  const fr = $('d3');
  if (!PRED_VKL || PROD || !D || predOtkaz || S.tab !== 'foto' || fr.dataset.lang === S.lang) return;
  const c = navigator.connection;
  if (c && (c.saveData || /(^|-)2g$/.test(c.effectiveType || ''))) return;
  clearTimeout(predT);
  predT = setTimeout(() => {
    const im = $('photo');
    if (!im.complete && im.getAttribute('src')) return im.addEventListener('load', predSoon, {once: true});
    if (S.tab !== 'foto' || fr.dataset.lang === S.lang) return;
    fr.dataset.lang = S.lang; fr.dataset.pred = '1'; fr.classList.add('pred'); fr.hidden = false;
    fr.src = src3d(true); gotovo = false; gz = {}; gzOt = 0;
  }, 700);
}

const vseFoto = () => ((D.vidy && D.vidy.foto) || []).filter(f => D.komnaty.some(x => x.id === f.komnata) && !fotoSkryt(f.komnata));
function go(step) {                      // следующий снимок; кончились в комнате — снимки следующей
  const all = vseFoto();
  if (all.length < 2) return;
  const now = all.indexOf(fotos()[S.shot]);
  const f = all[now < 0 ? (step > 0 ? 0 : all.length - 1) : (now + step + all.length) % all.length];
  S.room = D.komnaty.findIndex(x => x.id === f.komnata);
  S.shot = fotos().indexOf(f);
  draw();
}

const seredina = () => { const p = $('pan'); p.scrollLeft = (p.scrollWidth - p.clientWidth) / 2; };   // новый снимок — с середины
function vesEkran() {                 // тап по снимку — во весь экран, снимки этой комнаты (как на /demo)
  const list = fotos(); if (!list.length) return;
  Foto.zoom(list[S.shot].src, list.map(f => ({url: f.src})), {en: S.lang === 'en', names: list.map((_, i) => t('rakurs') + ' ' + (i + 1)), onPick: i => { S.shot = i; drawView(); }});
}

// Свой выпадающий список в цветах страницы вместо системного (владелец TG 3279).
function zakryt() {
  for (const box of document.querySelectorAll('.sel')) { box.lastElementChild.hidden = true; box.firstElementChild.setAttribute('aria-expanded', 'false'); }
}
function otkryt(box) {
  zakryt();
  const ul = box.lastElementChild;
  ul.hidden = false; box.firstElementChild.setAttribute('aria-expanded', 'true');
  (ul.querySelector('[aria-selected=true]') || ul.firstElementChild).focus();
}
function spisok(id, punkty, vybran, vybrat) {
  const box = $(id), btn = box.firstElementChild;
  btn.firstElementChild.textContent = punkty[vybran] || '';
  box.lastElementChild.replaceChildren(...punkty.map((text, i) => el('li', {role: 'option', tabindex: '-1', 'aria-selected': String(i === vybran), text,
    onclick: () => { zakryt(); btn.focus(); if (i !== vybran) vybrat(i); }})));
}

function setRoom(i, shot, quiet) {
  S.room = i; S.shot = shot || 0; $('scroll').scrollTop = 0; draw(); if (!quiet) tell({type: 'komnata', id: room().id});
}

function recolor(x, c) {              // тот же товар в другом цвете
  for (const k of ['msid', 'img', 'price', 'url']) if (c[k] != null) x[k] = c[k];
  zamenit3d(x); draw(); posleIzmeneniya(podpisTovara(x));
}

// ПОСЛЕ ИЗМЕНЕНИЯ — как на /demo (`devSet`, `swatchShow`, `vwAfterChange`; владелец TG 6071/6090, T-20261216-pokaz-zam Д): замена, цвет, пол и стены → на телефоне шторка
// вниз (иначе закрывает сцену), открыт «Интерьер» (не «Фото» и не «Планировка» со старой картинкой), коротко «что выбрано · цена». ПК — колонка рядом, не трогаем.
let tostT = 0;
function tost(text) {
  let b = document.getElementById('tost'); if (!b) { b = el('div', {id: 'tost', class: 'tost', role: 'status'}); document.querySelector('.view').append(b); }
  b.textContent = text; b.classList.add('on'); clearTimeout(tostT); tostT = setTimeout(() => b.classList.remove('on'), 2600);
}
const podpisTovara = x => [L(x, 'name'), x.price ? money(x.price) : ''].filter(Boolean).join(' · ');
function posleIzmeneniya(podpis) {
  if (!Sh.tel()) return;
  if (S.tab === 'foto' || S.tab === 'plan') { S.tab = 'interyer'; S.shot = 0; S.snova = true; draw(); }
  Sh.set(0);
  if (podpis) setTimeout(() => tost(podpis), 300);   // после того как шторка уехала вниз
}

let zhdu = null, zabyt = 0;           // строка, у которой нажали «Заменить» в боевом туре: {kom, msid}
function prinyat(d) {                 // товар сменили в самой 3D (панель у предмета) — та же строка колонки
  const r = D.komnaty.find(k => k.id === d.komnata), n = d.tovar;
  if (!r || !n) return;
  const list = items(r), msid = String(n.msid);
  const x = list.find(v => String(v.msid) === String(d.byl)) || list.find(v => v.tip === d.tip);
  if (!x || String(x.msid) === msid) return;
  const zapas = (x.zamena || []).find(v => String(v.msid) === msid), cvet = (x.cveta || []).find(v => String(v.msid) === msid);
  if (zapas) Object.assign(x, Object.fromEntries(['msid', 'name', 'name_en', 'name_ru', 'shop', 'price', 'img', 'url', 'cveta'].filter(k => k in zapas).map(k => [k, zapas[k]])));
  else {
    Object.assign(x, {msid: n.msid, name: n.name, name_ru: n.name, name_en: n.name, price: n.price, img: n.img, url: n.url, shop: n.shop || x.shop});
    if (!cvet) x.cveta = null;
  }
  S.zam[d.komnata + '|' + x.tip] = {type: 'zamena', komnata: d.komnata, tip: x.tip, msid: n.msid};
  menyal(d.komnata);
  draw(); posleIzmeneniya(podpisTovara(x));
}

function swatches(x) {
  if (!x.cveta || !x.cveta.length) return null;
  return el('div', {class: 'dots'}, ...x.cveta.map(c => el('button', {class: 'dot', style: 'background:' + (/^#[0-9a-f]{3,8}$/i.test(c.hex) ? c.hex : '#ccc'), title: c.name, 'aria-label': c.name,
    'aria-pressed': String(x.cveta.length === 1 || c.msid === x.msid), onclick: () => recolor(x, c)})));
}

function itemRow(x) {
  const dots = swatches(x);
  const swap = (PROD ? x.podbor : (x.zamena || []).length) ? el('button', {text: t('swap'), onclick: () => otkrytPodbor(x)}) : null;
  const url = /^(\/go\/|https:\/\/)/.test(x.url || '') ? x.url : null;
  // Z177 Ж10/Ж11: у товара и ссылки — метки для маяка магазина (`components/usage/beacon.js`, зона З): `data-item` = id товара каталога (`msid` — ключ товара, у товара без него — название), `data-shop` = домен
  const metka = {'data-item': x.msid ? String(x.msid).slice(0, 80) : null, 'data-shop': /^https:\/\//.test(url || '') ? new URL(url).hostname : null};
  const link = url ? el('a', {class: 'go', href: url, target: '_blank', rel: 'noopener', text: t('shop') + ' ↗', ...metka}) : null;                  // «В магазин» — всегда явной кнопкой (TG 3435)
  const vMagazin = (...kids) => url ? el('a', {class: 'tovar', href: url, target: '_blank', rel: 'noopener', ...metka}, ...kids) : kids[0];   // название и картинка — сразу в магазин
  const pic = x.img ? el('img', {src: x.img, alt: '', loading: 'lazy', onerror: ev => ev.target.replaceWith(el('span', {class: 'bez'}))}) : el('span', {class: 'bez'});   // фото не открылось (плитки нет) — как «нет фото», не битая картинка
  return el('article', {class: 'item'}, vMagazin(pic),
    el('div', {}, el('h3', {}, vMagazin(el('span', {text: L(x, 'name')}))), el('div', {class: 'line'}, el('span', {text: podpisPredmeta(L(x, 'tip'), hideShops() ? '' : x.shop, x.sht, x.nota ? t('netmodeli') : '')}), el('b', {text: x.price ? money(cost(x)) : ''})),
      dots, el('div', {class: 'acts'}, swap || el('span'), link)));
}

// «ЗАМЕНИТЬ В ИНТЕРЬЕРЕ» — ОДНО окно подбора из обоих мест (владелец TG 5814–5817, недоделка TG 5703): лист самой страницы тура («Выбрать диван (N)»:
// фильтры-пилюли, карточки «сейчас / по размеру», «Заменить · В магазин»), тот же, что открывает «Заменить» в карточке предмета в 3D. Свой короткий список
// оболочки (`openSwap`) убран: в боевом туре и на /test/ путь один — сообщение `podbor`; выбранное доезжает сообщением `predmet` (`prinyat`)
function otkrytPodbor(x) {
  zhdu = {kom: room().id, msid: String(x.msid)};
  vStsenu({type: 'podbor', komnata: room().id, tip: x.tip, msid: x.msid});
}

// Выбрал замену — как на /demo: список не мешает и новый товар сразу перед глазами в 3D (TG 3414)
function kZamene() {
  if (S.tab !== 'interyer') { S.tab = 'interyer'; S.shot = 0; S.snova = true; }
  if (Sh.tel()) Sh.set(0);
}

function finishes() {                     // пол и стены — тот же список, что у страницы 3D; выбор общий на квартиру
  if (!S.gruppy.length) return el('p', {class: 'none', text: t('nofin')});
  return el('div', {class: 'fin'}, ...S.gruppy.flatMap(g => [el('h4', {text: t(g.kind === 'walls' ? 'steny' : 'pol')}), ...g.variants.map(v => el('button', {'aria-pressed': String((S.otd[g.id] || g.vybrano) === v.id),
    onclick: () => { S.otd[g.id] = v.id; vStsenu({type: 'otdelka', gid: g.id, vid: v.id, fokus: true}); menyal(room().id); draw(); posleIzmeneniya(v.name); }},   // fokus — камера на пол (Д2); при повторе выбора после загрузки сцены (:616) флага нет
    v.img ? el('img', {src: v.img, alt: ''}) : el('i', {style: /^#[0-9a-f]{3,8}$/i.test(v.hex) ? 'background:' + v.hex : null}), el('span', {text: v.name})))]));
}

function drawCard() {
  $('face').hidden = !K.rieltor; if (!K.rieltor) { $('card').hidden = true; return; }
  const a = K.rieltor, photo = `background-image:url("${a.foto}")`;
  $('face').style.backgroundImage = `url("${a.foto}")`;
  $('face').setAttribute('aria-label', t('agent'));
  const tel = el('button', {class: 'big soft', text: t('phone'), onclick: e => { const n = L(a, 'tel'); e.target.replaceWith(el('a', {class: 'big soft', href: 'tel:' + n.replace(/[^+\d]/g, ''), text: n})); }});
  const zakr = el('button', {class: 'zakr', type: 'button', text: '✕', 'aria-label': t('zakryt'), onclick: () => { $('card').hidden = true; $('face').setAttribute('aria-expanded', 'false'); }});
  $('card').replaceChildren(zakr, el('div', {class: 'who'}, el('i', {style: photo}), el('div', {}, el('b', {text: L(a, 'imya')}), el('span', {text: t('agent')}))),
    el('a', {class: 'big fill', href: 'mailto:' + a.mail, text: t('contact')}), tel);
}

function drawResult() {              // экран результата /try: лист из объявления и чертёж с мебелью
  $('resc1').textContent = t('list'); $('resc2').textContent = t('chertezh'); $('res3d').textContent = t('v3d');
  $('reslist').src = D.list; $('reslist').alt = t('list');
  const fr = $('resplan');
  if (fr.dataset.lang !== S.lang) { fr.dataset.lang = S.lang; const u = new URL(src3d()); u.searchParams.set('vid', 'plan'); u.searchParams.set('chist', '1'); fr.src = u.href; }
}

const otmetitYazyk = () => document.querySelectorAll('.lang button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.l === S.lang)));

function yazyk(l) {                  // переключатель RU/EN — в самом низу списка и на экране «было | стало»; выбор остаётся в адресе
  if (!l || l === S.lang) return;
  S.lang = l; const u = new URL(location.href); u.searchParams.set('lang', l); history.replaceState(null, '', u);
  if (!PROD) return draw();
  try { localStorage.setItem(LANG_KEY, l); } catch (x) { /* без хранилища выбор живёт в адресе */ }
  zanovo();
}
function zanovo() {                  // боевой: названия и цены на новом языке знает только страница тура — грузим её заново, старые цифры не показываем
  if (D) q.set('komnata', room().id);
  D = K = null; gotovo = false; clearTimeout(S.zhdat);
  for (const id of ['tabs', 'flat', 'title', 'sub', 'list', 'plate', 'grow']) $(id).replaceChildren();
  zapusk();
}

// верх шторки — стоимость всей планировки и полоска из долей комнат (владелец TG 3339, 3374): выбранная комната выделена и при
// смене комнаты переезжает по полоске. Узлы не пересоздаются, иначе переезд не виден.
function plashka(all) {
  const box = $('plate');
  if (PROD && !cena(sum(all))) return box.replaceChildren();
  if (!box.querySelector('.pbar')) box.replaceChildren(el('span'), el('b'), el('div', {class: 'pbar', 'aria-hidden': 'true'}, el('i', {class: 'tut'})), el('em'));
  const [nazv, summa, bar, komn] = box.children, vsego = sum(all) || 1, tut = bar.querySelector('.tut');
  nazv.textContent = t('total'); summa.textContent = cena(sum(all));
  let do_ = 0; const doli = D.komnaty.map(x => { const d = {ot: do_, shir: sum(items(x)) / vsego * 100}; do_ += d.shir; return d; });
  const pct = v => v.toFixed(2) + '%', key = doli.map(d => pct(d.shir)).join();
  if (bar.dataset.key !== key) {      // разделы — по одному на комнату с товарами
    bar.dataset.key = key; bar.querySelectorAll('s').forEach(n => n.remove());
    tut.before(...doli.filter(d => d.shir > 0).map(d => el('s', {style: `left:${pct(d.ot)};width:${pct(d.shir)}`})));
  }
  tut.style.left = pct(doli[S.room].ot); tut.style.width = pct(doli[S.room].shir);
  komn.textContent = PROD && !cena(sum(items(room()))) ? '' : `${t('etakom')} ${money(sum(items(room())))}`;   // боевой: нет цен — не «0»
}

// разделы списка на телефоне — как на /demo: строка «Отделка ›», внутри «← Назад»
function razdel(r) {
  const fin = S.sub === 'fin', g = S.gruppy.find(x => x.kind !== 'walls') || S.gruppy[0];
  const v = g && g.variants.find(x => x.id === (S.otd[g.id] || g.vybrano));
  $('app').classList.toggle('v-fin', fin);
  $('grow').replaceChildren(el('b', {text: t('fin')}), el('span', {text: v ? `${t(g.kind === 'walls' ? 'steny' : 'pol')}: ${v.name}` : ''}), el('i', {text: '›'}));
  $('gback').textContent = '← ' + t('back'); $('gtitle').textContent = t('fin');
  const n = items(r).length;
  Sh.texts(() => chipTekst(t('chip'), n, cena(sum(items(r)))), '⌄ ' + t('svernut'));
}

function agentu() {                   // кнопки агента внизу списка (по его ключу); от данных квартиры не зависят — видны и во время загрузки
  $('prav').hidden = $('ssyl').hidden = !(PROD && q.get('k')); $('prav').textContent = t('pravka'); $('ssyl').textContent = t('ssylka');
}

// Вкладку пишем в адрес ТОЛЬКО когда человек её переключил (первое открытие адрес не трогает): обновление страницы остаётся на ней, новая
// ссылка без параметра — «Фото» (TG 5728/5716). replaceState: «назад» не копит по записи на каждую вкладку
function adresVkladki() {
  if (S.zapisano === undefined) { S.zapisano = S.tab; return; }
  if (S.zapisano === S.tab) return;
  S.zapisano = S.tab;
  const u = new URL(location.href); u.searchParams.set('vkladka', S.tab); u.searchParams.delete('vid'); history.replaceState(null, '', u);
}
function draw() {
  const r = room(), all = D.komnaty.flatMap(items), res = S.ekran === 'rezultat';
  adresVkladki();
  document.documentElement.lang = S.lang; document.title = t('title');
  $('res').hidden = !res; $('app').hidden = res; document.body.classList.toggle('na-rezultate', res);
  otmetitYazyk();
  if (res) { $('podsk').hidden = true; return drawResult(); }
  $('tabs').replaceChildren(...tabs().map(k => el('button', {role: 'tab', 'aria-selected': String(S.tab === k), text: t(k), onclick: () => { S.tab = k; S.shot = 0; S.snova = true; draw(); }})));
  $('snap').textContent = '📷 ' + t('snap');
  agentu();
  $('room').hidden = $('style').hidden = false;
  spisok('room', D.komnaty.map(x => L(x, 'title') + (x.area_m2 ? ' ' + m2(x.area_m2) : '')), S.room, setRoom);
  [...$('room').lastElementChild.children].forEach((li, i) => D.komnaty[i] && li.setAttribute('data-usage', 'room:' + String(D.komnaty[i].id).slice(0, 34)));   // метки маяка (зона З): комната
  spisok('style', [t('scandi')], 0, () => {});
  const f = K.kvartira, rooms = f.komnat || D.komnaty.filter(x => /^(living|bedroom|room)/.test(x.id)).length;
  const area = f.area_m2 || D.komnaty.reduce((a, x) => a + (+x.area_m2 || 0), 0);
  $('flat').replaceChildren(...[f.cena ? el('span', {class: 'chip', text: t('choice')}) : null, f.cena ? el('div', {class: 'price', text: money(f.cena[S.lang])}) : null,
    el('div', {class: 'meta'}, rooms ? el('span', {text: rooms + t('rooms')}) : null, area ? el('span', {text: m2(Math.round(area))}) : null,
      L(f, 'etazh') ? el('span', {text: L(f, 'etazh') + ' ' + t('floor')}) : null),
    L(f, 'adres') ? el('div', {class: 'addr', text: L(f, 'adres')}) : null].filter(Boolean));
  $('title').replaceChildren(L(r, 'title') + ' ', ...(cena(sum(items(r))) ? [el('small', {text: `(${cena(sum(items(r)))})`})] : []));
  $('sub').replaceChildren(...['items', 'fin'].map(k => el('button', {role: 'tab', 'aria-selected': String(S.sub === k), text: t(k), onclick: () => { S.sub = k; draw(); }})));
  $('list').replaceChildren(...(S.sub === 'fin' ? [finishes()] : items(r).length ? items(r).map(itemRow) : [el('p', {class: 'none', text: !mebelStavitsya(r) && r.pochemu || t(mebelStavitsya(r) ? 'mebelstavim' : 'none')})]));
  document.querySelector('.total').hidden = PROD && !cena(sum(all));
  $('tl').textContent = t('total'); $('ts').textContent = money(sum(all));
  $('tc').textContent = `${t('picked')}: ${all.length} ${plural(all.length)}`;
  $('xsh').setAttribute('aria-label', t('svernut'));
  plashka(all); razdel(r);
  drawCard(); drawView();
}


function naEkran(ekran) {             // «было | стало» и обратно; адрес помнит экран — «назад» работает
  S.ekran = ekran; const u = new URL(location.href);
  if (ekran === 'rezultat') u.searchParams.set('ekran', ekran); else u.searchParams.delete('ekran');
  history.pushState(null, '', u); draw();
}
$('res3d').onclick = () => { S.tab = 'interyer'; S.snova = true; naEkran('3d'); };
function staryj(plan, sam) {              // прежний тур со всеми инструментами: правка, подтверждение, свои кнопки; туда же — если новая оболочка не поднялась
  const u = new URL(location.href); u.searchParams.set('staryj', '1'); try { const rm = D && room(); if (rm && rm.id) u.searchParams.set('komnata', String(rm.id).slice(0, 80)); } catch (e) {}   /* Z177 Ж8: возврат из правки — на ту же комнату; ключ агента k остаётся в адресе */ if (sam) u.searchParams.set('otkat', '1'); if (plan === true) u.hash = 'plan'; location.replace(u.href);
}
$('prav').onclick = () => staryj(true);
addEventListener('popstate', () => { if (!D) return; S.ekran = new URLSearchParams(location.search).get('ekran') === 'rezultat' ? 'rezultat' : '3d'; draw(); });
$('reslang').onclick = $('langniz').onclick = e => yazyk(e.target.dataset.l);
$('grow').onclick = () => { S.sub = 'fin'; $('scroll').scrollTop = 0; draw(); };
$('gback').onclick = () => { S.sub = 'items'; $('scroll').scrollTop = 0; draw(); };
Sh.wire();
for (const box of document.querySelectorAll('.sel')) {
  const btn = box.firstElementChild, ul = box.lastElementChild;
  btn.onclick = () => (ul.hidden ? otkryt(box) : zakryt());
  box.onkeydown = e => {             // стрелки ходят по пунктам, Enter выбирает, Escape закрывает
    const vse = [...ul.children], i = vse.indexOf(document.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (ul.hidden) return otkryt(box); vse[(i + (e.key === 'ArrowDown' ? 1 : -1) + vse.length) % vse.length].focus(); }
    else if (i >= 0 && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); vse[i].click(); }
    else if (e.key === 'Escape' && !ul.hidden) { e.stopPropagation(); zakryt(); btn.focus(); }
  };
}
addEventListener('click', e => { if (!e.target.closest('.sel')) zakryt(); });
addEventListener('blur', () => zakryt());   // щелчок по 3D (другой документ) тоже закрывает список
$('prev').onclick = () => go(-1);
Foto.wire($('pan'), {many: () => vseFoto().length > 1, go, open: vesEkran});
$('snap').onclick = () => {                 // один снимок того, что сейчас на экране, за одно нажатие
  if (PROD) {                               // боевой тур: «Сделать фото» — та же кнопка, что на странице 3D
    podskazkaUbrat();
    Sh.set(0);
    if (fotos().length) { S.tab = 'foto'; S.shot = 0; return draw(); }   // снимок комнаты уже есть
    S.tab = 'interyer'; S.snova = true; S.snap = room().id; draw();
    if (gotovo) { vStsenu({type: 'foto', komnata: S.snap}); S.snap = ''; }
    return;
  }
  if (sn && sn.st === 'hod') return;
  podskazkaUbrat();
  sn = {komnata: room().id, st: 'hod'}; snimokUi();
  tell({type: 'snimok', komnata: room().id});
};
$('podskx').onclick = podskazkaUbrat;
$('snimok').onclick = () => {
  if (!sn || sn.st === 'hod') return;
  if (sn.st === 'gotovo') pokazatSnimok();
  sn = null; snimokUi();
};
$('next').onclick = () => go(1);
$('gpovtor').onclick = () => {
  if (S.tab === 'foto' && S.fotoBeda) { S.fotoBeda = ''; $('photo').removeAttribute('src'); gzOt = 0; return drawView(); }   // снимок — заново, страницу 3D не трогаем
  $('d3').dataset.lang = ''; gzOt = 0; drawView();   // gzOt — минута «долго» (карточка E-3D-DOLGO) считается заново
};
$('face').onclick = () => { $('card').hidden = !$('card').hidden; $('face').setAttribute('aria-expanded', String(!$('card').hidden)); };
$('veil').onclick = e => { if (e.target === $('veil')) $('veil').hidden = true; };
addEventListener('keydown', e => { if (e.key === 'Escape') { $('veil').hidden = true; $('card').hidden = true; } });
function ssylka() {                  // ссылка покупателя: без ключа правки и служебного; без языка — у покупателя по его телефону (TG 3329)
  const u = new URL(location.pathname.replace(/\/+$/, ''), location.origin); u.searchParams.set('quiz', '1'); return u.href;
}
$('ssyl').onclick = async () => {   // агенту: ссылка для покупателя — без ключа правки
  const b = $('ssyl'), url = ssylka();
  try {
    if (navigator.share && matchMedia('(pointer:coarse)').matches) { await navigator.share({title: document.title, url}); if (window.usage && typeof window.usage.copied === 'function') window.usage.copied(); return; }
    await navigator.clipboard.writeText(url);
    if (window.usage && typeof window.usage.copied === 'function') window.usage.copied();   // маяк (зона З): «ссылка покупателю скопирована» → `tour.link_copied`
    b.textContent = t('copied'); setTimeout(() => { b.textContent = t('ssylka'); }, 2200);
  } catch (e) { if (e.name !== 'AbortError') window.prompt(t('ssylka'), url); }
};
// Человек прошёл в другую комнату в 3D. На «Фото» и «Планировке» страница 3D спрятана — оттуда комнату (а с ней полоску суммы)
// она не двигает: полоска переезжает только вместе с тем, что человек видит (TG 3412).
function komnataIzTriDe(d) {
  if (S.tab === 'foto' || S.tab === 'plan') return;
  const i = D.komnaty.findIndex(x => x.id === d.id);
  const vid = d.vid === 'interyer' ? d.vid : S.tab;
  if (i >= 0 && (i !== S.room || vid !== S.tab)) { if (i !== S.room) $('scroll').scrollTop = 0; S.room = i; S.tab = vid; S.shot = 0; draw(); }
}
// ОКНО ПОДБОРА ТОВАРА — ВСЕГДА ПОВЕРХ ПРАВОЙ ПАНЕЛИ (владелец TG 5703: «открывать поверх правой панели, а не рядом»; кнопка «Заменить
// в интерьере» и клик по самому товару открывают одно и то же окно). Окно живёт в странице тура и кончается у края её рамки, то есть рядом
// с панелью, а не над ней. Пока оно открыто, рамка (iframe) растёт до панели, а окно ставится ровно на её место: ПК — панель справа,
// телефон и узкий экран — весь экран (шторка внизу тоже закрыта). Окно комнаты (`#shot`) держит прежние границы (`pokaz-vid.css`),
// поэтому сцена не пересчитывается. Закрыли окно — рамка возвращается. Тур перезагрузился — рамку тоже сбрасываем.
let podborOtkryt = false, podborT = 0;
function podborMesto(open) {
  clearTimeout(podborT);
  const fr = $('d3'), root = fr.contentDocument && fr.contentDocument.documentElement;
  if (!root) return;
  podborOtkryt = open;
  if (!open) {   // окно уезжает за край анимацией — рамку возвращаем, когда оно уехало
    podborT = setTimeout(() => { fr.style.cssText = ''; root.classList.remove('pokaz-shir'); }, 260);
    return;
  }
  const V = fr.parentElement.getBoundingClientRect(), pn = document.querySelector('.panel'), P = pn ? pn.getBoundingClientRect() : null;
  const bok = !!P && P.width > 0 && P.left >= V.right - 2 && innerWidth > 700;   // панель справа от 3D; иначе она снизу
  const T = bok ? {left: Math.min(V.left, P.left), top: Math.min(V.top, P.top), right: Math.max(V.right, P.right), bottom: Math.max(V.bottom, P.bottom)}
    : {left: 0, top: 0, right: innerWidth, bottom: innerHeight};
  const Sh = bok ? P : T, put = (k, v) => root.style.setProperty('--pk-' + k, Math.round(v) + 'px');
  fr.style.cssText = `position:fixed;inset:auto;left:${T.left}px;top:${T.top}px;width:${T.right - T.left}px;height:${T.bottom - T.top}px;z-index:50`;
  put('l', V.left - T.left); put('t', V.top - T.top); put('r', T.right - V.right); put('b', T.bottom - V.bottom);
  put('sl', Sh.left - T.left); put('st', Sh.top - T.top); put('sw', Sh.right - Sh.left); put('sh', Sh.bottom - Sh.top);
  root.classList.add('pokaz-shir');
}
$('d3').addEventListener('load', () => {
  podborOtkryt = false; $('d3').style.cssText = ''; turSboj = '';
  try {                                // сбой скрипта страницы 3D, пока она не готова, — текстом в карточку «3D не загрузилось» (Z114)
    $('d3').contentWindow.addEventListener('error', ev => { if (!gotovo && ev && ev.message) turSboj = ev.message + (ev.filename ? ' (' + imyaFajla(ev.filename) + ':' + (ev.lineno || 0) + ')' : ''); });
  } catch (e) { /* рамка не нашего адреса — не наше */ }
});
addEventListener('resize', () => { if (podborOtkryt) podborMesto(true); });
addEventListener('message', e => {   // от страницы 3D: «готова» и «человек перешёл в другую комнату»
  if (e.origin !== location.origin || !e.data) return;   // без «!D»: в боевом туре данные сами приходят сообщением
  if (e.data.type === 'plan-kadr' && ['d3', 'resplan'].some(id => $(id) && e.source === $(id).contentWindow)) return Foto.zoom(e.data.url, [{url: e.data.url}], {en: S.lang === 'en'});   // чертёж на весь экран
  if (e.source !== $('d3').contentWindow) return;
  if (e.data.type === 'gruz' || e.data.type === 'dannye') slyshno = Date.now();
  if (PROD && e.data.type === 'dannye') { prishli(e.data.d); return zhdiOff(); }   // первые данные — оболочка уже нарисована под заглушкой; снимаем в том же ходе (Z45)
  if (PROD && e.data.type === 'foto-gotovo') return fotoGotovo(e.data.komnata);
  if (PROD && e.data.type === 'foto-beda') return fotoBedaPrinyat(e.data);
  if (PROD && e.data.type === 'staryj') return staryj(e.data.plan);
  if (e.data.type === 'opros') {
    $('app').classList.toggle('opros', !!e.data.open);
    if (e.data.open && S.tab === 'foto') { S.tab = 'interyer'; S.shot = 0; S.snova = true; draw(); }   // опрос — в рамке 3D: на «Фото» она скрыта, и экран остаётся пустым
    return;
  }
  if (e.data.type === 'podbor-okno') { podborMesto(!!e.data.open); return; }
  if (e.data.type === 'gotovo') { gotovo = true; clearTimeout(S.zhdat); if (!D) return; }
  if (!D) return;
  if (e.data.type === 'gotovo') {
    gotovo = true; drawView();
    Object.values(S.zam).forEach(vStsenu);
    if (S.snap) { vStsenu({type: 'foto', komnata: S.snap}); S.snap = ''; }
    for (const [gid, vid] of Object.entries(S.otd)) vStsenu({type: 'otdelka', gid, vid});
    return;
  }
  if (e.data.type === 'otdelka-spisok') { S.gruppy = e.data.gruppy || []; if (S.ekran !== 'rezultat') { if (S.sub === 'fin') draw(); else razdel(room()); } return; }   // строке «Отделка ›» нужен пол сразу
  if (e.data.type === 'plan-kasanie') { Pl.podsk = false; planUi(); return; }   // первое касание в правке — подсказка «Перетащите…» убрана (закрывала подпись комнаты на телефоне)
  if (e.data.type === 'plan-sostav') { Pl.est = !!e.data.est; planUi(); return; }   // на плане есть что двигать
  if (e.data.type === 'plan-istoriya') { Pl.nazad = !!e.data.nazad; Pl.vpered = !!e.data.vpered; planUi(); return; }
  if (e.data.type === 'plan-gotovo') { izmPokazat(e.data); return; }
  if (e.data.type === 'gruz') { gz = e.data; gruzka(); return; }
  if (e.data.type === 'predmet') { prinyat(e.data); return; }
  if (e.data.type === 'snimat') { izm[e.data.komnata] = {izm: !!e.data.izm, mozhno: !!e.data.mozhno}; snimokUi(); return; }
  if (!PROD && e.data.type === 'zakaz-foto') { if (sn && sn.st === 'hod' && sn.komnata === e.data.komnata) zakazat(e.data.komnata, e.data.body); return; }
  if (e.data.type === 'vydelen') { document.querySelector('.view').classList.toggle('vybran', e.data.open !== false); if (e.data.open === false) return; $('card').hidden = true; $('face').setAttribute('aria-expanded', 'false'); return; }   // панель предмета не под карточкой риелтора
  if (e.data.type === 'panel') {
    document.querySelector('.view').classList.toggle('vybor', !!e.data.open); clearTimeout(zabyt);
    if (!e.data.open) zabyt = setTimeout(() => { zhdu = null; }, 3000);    // закрыл без выбора: следующая новая колонка (стиль) — не замена
    if (!e.data.open) Sh.layout();                                         // колонка снова видна — шторка на своё место
    return;
  }
  if (e.data.type === 'zameneno') { if (!e.data.ok) console.warn('замена не легла в 3D:', e.data.msid); return; }
  if (e.data.type === 'komnata') komnataIzTriDe(e.data);
});

// Заглушка «Загружаем планировку…» (Z45, владелец TG 6410): у человека с ключом правки (`?k=`) оболочку не показываем, пока страница внутри не решила, кто он — покупатель дизайна
// или агент до «Подтвердить» (тогда она уводит в мастер, и оболочка вообще не мелькает). Класс ставит скрипт в <head> (`pokaz-sloy.ts`), снимаем: первые данные, переход, 15 с.
function zhdiOff() { document.documentElement.classList.remove('zhdi'); }
function prishli(d) {                 // состав квартиры от страницы тура: первый раз — рисуем всё, дальше — обновляем колонку
  const bylo = D ? room().id : q.get('komnata'), pervyj = !D;
  D = K = d;
  if (PROD) D.komnaty.forEach(k => { const p = items(k).map(x => String(x.msid)).join('|'); if (!p) return; if (!(k.id in bazaSostava)) bazaSostava[k.id] = p; else if (bazaSostava[k.id] !== p) menyal(k.id); });   // боевой тур: товар заменили в окне подбора 3D — состав комнаты не тот, что пришёл первым (Z6)
  const i = D.komnaty.findIndex(x => x.id === bylo);
  S.room = i >= 0 ? i : Math.max(0, D.komnaty.findIndex(x => items(x).length));
  if (!tabs().includes(S.tab) || (pervyj && S.tab === 'foto' && !fotos().length)) S.tab = 'interyer';   // у комнаты нет фото — покупателю пустую вкладку не показываем
  const k = zhdu && D.komnaty.find(r => r.id === zhdu.kom);      // выбранное в окне подбора доезжает новой колонкой
  if (k && items(k).length && !items(k).some(x => String(x.msid) === zhdu.msid)) { zhdu = null; kZamene(); }
  draw();
}
// В прежний тур сами уходим, только если рамка МОЛЧИТ 25 с (ни хода, ни данных): на медленной сети ход идёт — ждём до 60 с,
// как надпись «не загрузилось». Считаем случаи на сервере (`otkat=1`).
let zhdatS = 0, slyshno = 0;
function proverit() {
  if (gotovo) return;
  const ostalos = Math.min(slyshno + 25000, zhdatS + 60000) - Date.now();
  if (ostalos > 0) S.zhdat = setTimeout(proverit, ostalos); else staryj(false, true);
}
function zhdatRamku() { zhdatS = slyshno = Date.now(); S.zhdat = setTimeout(proverit, 25000); }
function zapusk() {                   // боевой: сперва страница тура, колонка — когда она пришлёт данные
  S.tab = S.tab || 'interyer';
  otmetitYazyk(); agentu();
  const fr = $('d3'); fr.dataset.lang = S.lang; fr.hidden = false; $('empty').hidden = false; $('empty').textContent = t('zhdem');
  fr.onload = () => { if (!gotovo) zhdatRamku(); };
  setTimeout(zhdiOff, 15000);          // страница молчит — не прячем оболочку дольше (её надпись загрузки и 25-секундный откат работают как прежде)
  fr.src = src3d(); document.title = t('title'); document.documentElement.lang = S.lang;
  $('card').hidden = $('face').hidden = true; $('prev').hidden = $('next').hidden = $('snap').hidden = true;
  document.querySelector('.total').hidden = true; $('room').hidden = $('style').hidden = true;
  Sh.layout();
}
const json = u => fetch(u, {cache: 'no-cache'}).then(r => { if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); });
if (PROD && window.frameElement && window.frameElement.id === 'd3') { const u = new URL(location.href); u.searchParams.set('embed', '1'); location.replace(u.href); }
else if (PROD) zapusk(); else json(rel('data', 'pokaz.json')).then(d => {
  D = K = d;
  const i = D.komnaty.findIndex(x => x.id === q.get('komnata'));
  S.room = i >= 0 ? i : Math.max(0, D.komnaty.findIndex(x => items(x).length));
  if (!tabs().includes(S.tab) || (S.tab === 'foto' && !fotos().length)) S.tab = 'interyer';   // открываемся на комнате: на ней кнопка «Сделать фото» (TG 3314)
  draw();
  $('card').hidden = !matchMedia('(min-width:701px)').matches;   // на ПК карточка риелтора открыта, как в кадре; на телефоне — по фото
  $('face').setAttribute('aria-expanded', String(!$('card').hidden));
}).catch(e => {
  $('gruz').hidden = true; $('empty').hidden = false; $('empty').textContent = T[S.lang].load; console.error(e);
  if (window.pokazOshibka) window.pokazOshibka({shag: 'dannye', kod: 'E-DANNYE', tekst: String((e && e.message) || e)});   // карточка с кодом (Z114)
});   // «Загружаем…» сторожа (pokaz-sloy STRAZH) убираем — данных нет
