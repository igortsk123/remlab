// Страница сотни внутри оболочки показа (?embed=1): нужный вид и комната по сообщениям оболочки, свои панели спрятаны.
// Без ?embed=1 или вне iframe не делает ничего — страница ведёт себя как раньше.
(function () {
  // боевой тур /try: сервер ставит window.__POKAZ первым скриптом — адрес страницы она потом переписывает сама
  var boi = window.__POKAZ || null, q = new URLSearchParams(boi ? boi.q : location.search);
  if ((!boi && q.get('embed') !== '1') || window.parent === window) return;
  function en() { return (typeof LANG === 'string' ? LANG : q.get('lang')) === 'en'; }
  document.documentElement.classList.add('pokaz-vid');
  // «Перейти к планировке» открыла бы вкладку старой страницы внутри рамки без её меню — уводим оболочку в старый тур на «План»
  if (boi) document.addEventListener('click', function (e) {
    var b = e.target && e.target.closest && e.target.closest('[data-trph="plan"],[data-tr-confirm]');
    if (!b) return;
    e.preventDefault(); e.stopPropagation();
    window.parent.postMessage({type: 'staryj', plan: true}, location.origin);
  }, true);
  if (!boi) document.documentElement.classList.add('pokaz-demo');   // показ: своих заказов фото у страницы нет
  if (q.get('chist') === '1') document.documentElement.classList.add('pokaz-chist');
  var want = {vid: q.get('vid') || 'interyer', komnata: q.get('komnata') || ''}, shown = '', here = '';
  // ПОДГРУЗКА БЕЗ СЦЕНЫ (A4, владелец TG 6074/6081): `?pre=1` — оболочка держит рамку под «Фото». Страница грузит данные и движок, модели комнат качает очередь
  // страницы (гостиная → спальня → детская → остальные), а сцену и окно комнаты НЕ строит — видеоконтекста нет. Первое же сообщение `vid` снимает режим, и та же
  // страница строит сцену из уже лежащих файлов, без повторной загрузки страницы.
  window.__preOnly = !boi && q.get('pre') === '1';
  function preOtpustit() {
    if (!window.__preOnly) return;
    window.__preOnly = false;
    try { if (typeof MC !== 'undefined' && MC_IOS && !MC_IOS_ON) MC.ok = false; } catch (e) { /* iPhone: докачка снята, чтение с устройства остаётся */ }
  }
  var preStart = false;

  // Вид сверху — на молочно-сером фоне вместо зелёной земли вокруг дома (владелец TG 3356). В прогулке земля и небо за окнами
  // остаются. Сцену и рисовалку берём крючком инструментов three — сам движок и страница /demo не меняются.
  var novye = [], sceny = [], risovalki = [];
  var kryuk = window.__THREE_DEVTOOLS__ || (window.__THREE_DEVTOOLS__ = new EventTarget());
  kryuk.addEventListener('observe', function (e) {
    var o = e.detail;
    if (o && o.isScene) { novye.push(o); if (novye.length > 24) novye.shift(); }
    else if (o && typeof o.setClearColor === 'function') { risovalki.push(o); if (risovalki.length > 8) risovalki.shift(); }
  });
  function zemlya(sc) {
    return sc.children.filter(function (g) {
      return g.isGroup && g.children.some(function (m) { return m.isMesh && m.material && m.material.color && m.material.color.getHex() === 0x7e8a6c; });
    })[0];
  }
  // КВАРТИРА ПО ЦЕНТРУ И ВПИСАНА (владелец TG 3393/3394): угол камеры не трогаем. Меряем, где квартира на экране, и двигаем
  // только окно камеры (увеличение и сдвиг): нажатия и вращение пальцем остаются точными.
  var nadoVpisat = false, klyuch = '', vhod = 0;
  function sverhuGotov() {
    var k = window.__vidyKvartiry, s = k && k.state(), l = document.getElementById('vkLoad');
    return !!(s && s.open && s.style !== 'walk' && s.ready && l && getComputedStyle(l).display === 'none');
  }
  // Масштаб человека (кнопки «+»/«−», щипок, колесо) — в узких пределах вокруг вписанного вида (TG 3399).
  var U_MIN = 0.85, U_MAX = 1.35, u = 1, vid = null;
  function masshtab(k) { u = Math.min(U_MAX, Math.max(U_MIN, u * k)); if (vid) primenit(); }
  function tochki(sc) {                                     // углы всего видимого в пространстве квартиры
    var V = sc.position.constructor, t = [];
    (function obhod(o) {
      if (!o.visible || o.name === 'contact-shadow') return;       // мягкая тень под квартирой шире самой квартиры
      var g = o.isMesh && o.geometry;
      if (g) {
        if (!g.boundingBox) g.computeBoundingBox();
        var bb = g.boundingBox;
        for (var i = 0; i < 8; i++) t.push(new V(i & 1 ? bb.max.x : bb.min.x, i & 2 ? bb.max.y : bb.min.y, i & 4 ? bb.max.z : bb.min.z).applyMatrix4(o.matrixWorld));
      }
      o.children.forEach(obhod);
    })(sc);
    return t;
  }
  function primenit() {                                     // окно камеры: квартира — в середине свободного места экрана
    var c = vid.cam, k = vid.z * u;
    c.zoom = k;
    c.setViewOffset(vid.W, vid.H, vid.cx * k, vid.cy * k + vid.H / 2 - (SVERH + vid.H - NIZ) / 2, vid.W, vid.H);
    c.updateProjectionMatrix();
  }
  var SVERH = 66, NIZ = 66, BOK = 14;                       // сверху вкладки, снизу выбор комнаты и стиля
  function zamer(cam) {                                     // где квартира при увеличении 1 и без сдвига
    cam.zoom = 1; cam.clearViewOffset(); cam.updateProjectionMatrix();
    var p = vid.t[0].clone(), x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    vid.t.forEach(function (q) { p.copy(q).project(cam); x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); });
    var W = vid.W, H = vid.H, w = (x1 - x0) / 2 * W, h = (y1 - y0) / 2 * H;
    vid.cx = (x0 + x1) / 4 * W;                             // середина квартиры от середины экрана, пиксели
    vid.cy = -(y0 + y1) / 4 * H;
    return Math.min(2.6, Math.max(0.5, Math.min((W - 2 * BOK) / w, (H - SVERH - NIZ) / h)));
  }
  function vpisat(sc, cam, el) {
    var W = el.clientWidth, H = el.clientHeight;
    if (!W || H <= SVERH + NIZ) return;
    var t = tochki(sc);
    if (!t.length) return;
    vid = {cam: cam, W: W, H: H, t: t, povorot: cam.quaternion.clone(), shir: cam.right - cam.left};
    vid.z = vid.z0 = zamer(cam);
    u = 1; primenit();
    nadoVpisat = false;
  }
  // камеру подвинула сама страница (докручивает свой кадр) или крутят пальцем — квартира остаётся вписанной и в середине
  function povernuli(cam) {
    if (!vid || vid.cam !== cam) return;
    var shir = cam.right - cam.left, kadr = Math.abs(shir - vid.shir) > vid.shir * 0.001;
    if (!kadr && vid.povorot.equals(cam.quaternion)) return;
    vid.povorot.copy(cam.quaternion); vid.shir = shir;
    var z = zamer(cam);
    if (kadr) vid.z = vid.z0 = z; else vid.z = Math.min(vid.z0, z);
    primenit();
  }
  function knopki() {
    var box = document.getElementById('vkBox');
    if (!box || document.getElementById('pokazZum')) return;
    var d = document.createElement('div');
    d.id = 'pokazZum';
    [['+', 1.12], ['\u2212', 1 / 1.12]].forEach(function (x) {
      var b = document.createElement('button');
      b.type = 'button'; b.textContent = x[0]; b.onclick = function () { masshtab(x[1]); };
      b.setAttribute('aria-label', x[0]);
      d.appendChild(b);
    });
    box.appendChild(d);
  }
  function kryuchok(r) {
    var f = r.render;
    r.pokazVpis = true;
    r.render = function (sc, cam) {
      if (cam && cam.isOrthographicCamera && sceny.some(function (x) { return x.sc === sc; })) {
        if (nadoVpisat) { sc.updateMatrixWorld(); vpisat(sc, cam, r.domElement); }
        else povernuli(cam);
      }
      return f.apply(this, arguments);
    };
  }

  // Камера, которой нарисован кадр окна комнаты, — тем же крючком three: нужна прогулке и фото «как на экране»
  var kadr = null;
  function slushat(r) {
    var f = r.render;
    r.pokazKadr = true;
    r.render = function (sc, cam) {
      var el = r.domElement;
      if (cam && cam.isPerspectiveCamera && el.clientHeight && Math.abs(cam.aspect - el.clientWidth / el.clientHeight) < 0.02) kadr = {cam: cam, el: el};
      var rez = f.apply(this, arguments);
      if (shag && kadr && kadr.cam === cam) kadrShag(cam);
      return rez;
    };
  }

  // ФОТО ПО КНОПКЕ «КАК НА ЭКРАНЕ» (TG 3365/3418)
  function kameraEkrana() {                                 // формат службы рендера: метры, оси three (x, высота, план_y)
    if (!kadr || !kadr.el.isConnected || !kadr.el.clientWidth) return null;
    var c = kadr.cam, m = c.matrixWorld.elements;
    function okr(x) { return Math.round(x * 10000) / 10000; }
    function os(i, z) { var l = Math.hypot(m[i], m[i + 1], m[i + 2]) || 1; return [okr(z * m[i] / l), okr(z * m[i + 1] / l), okr(z * m[i + 2] / l)]; }
    return {pos: [okr(m[12]), okr(m[13]), okr(m[14])], dir: os(8, -1), up: os(4, 1), vfov: okr(c.getEffectiveFOV()), w: kadr.el.clientWidth, h: kadr.el.clientHeight,
      off_y: c.view && c.view.enabled ? okr(c.view.offsetY / c.view.fullHeight) : 0};
  }
  window.pokazKamera = kameraEkrana;

  // Оболочке — «комнату меняли» (замена или перестановка; до этого кнопки 📷 нет) и «здесь фото возможно»: сервер снимает
  // комнату, где каждый предмет — товар из данных (ковёр, картину и зеркало берёт из варианта); кухню и санузел — пока нет
  var byloRasst = {}, soobshcheno = '';
  function podpis() {
    return items.map(function (it) { var k = skuOf(it) || {}; return [k.sid || k.pid || k.msid || '', Math.round(it.x), Math.round(it.y), Math.round(it.rot || 0)].join(':'); }).join('|');
  }
  function mozhnoSnyat() {
    return items.length > 0 && items.every(function (it) { var k = skuOf(it) || {}; return !!(k.sid || k.pid) || /ков[её]р|картин|зеркал/i.test(it.role); });
  }
  function zapomnit() { var v = allVariants()[cur], kom = v && roomIdOf(v); if (kom && byloRasst[kom] == null) byloRasst[kom] = podpis(); }
  function snimatMozhno() {
    if (!okno() || typeof VW === 'undefined' || VW.mode !== 'walk' || !kameraEkrana()) return;
    var v = allVariants()[cur];
    if (!v) return;
    zapomnit();
    var m = {type: 'snimat', komnata: roomIdOf(v), izm: podpis() !== byloRasst[roomIdOf(v)], mozhno: mozhnoSnyat()}, s = JSON.stringify(m);
    if (s !== soobshcheno) { soobshcheno = s; window.parent.postMessage(m, location.origin); }
  }
  // Z6: фото комнаты готово (событие страницы 3D `remlab:photo`, и у кнопки, и у подхваченного заказа) — оболочка прячет 📷 до новой правки.
  // Комнату берём по кадрам события; если с заказа её уже правили (состояние другое) — не сообщаем: 📷 остаётся
  document.addEventListener('remlab:photo', function (e) {
    var d = e.detail || {}, l = d.shots || [], vs = allVariants(), v = null;
    for (var i = 0; i < vs.length; i++) if (l[0] && vs[i].id === l[0].vid) v = vs[i];
    if (!v) v = vs[cur];
    if (!v || (v === vs[cur] && d.stateId && typeof curStateId === 'function' && d.stateId !== curStateId())) return;
    window.parent.postMessage({type: 'foto-gotovo', komnata: roomIdOf(v)}, location.origin);
  });
  function zakazFoto(komnata) {                           // что и откуда видно — оболочке; заказ и ожидание ведёт она
    var body = null;
    try {
      var v = allVariants()[cur], cam = kameraEkrana();
      if (v && roomIdOf(v) === komnata && cam && okno()) {
        body = vwRenderReq();                               // расстановка — той же функцией, что у кнопки самой страницы
        delete body.cams;
        body.set = 'pokaz';
        body.live_cam = cam;
        var pol = devFloor();                              // пол с экрана (тот же, что отдан живой сцене): без него фото снималось бы с полом по умолчанию
        if (pol) body.floor = pol;
      }
    } catch (e) { body = null; }
    window.parent.postMessage({type: 'zakaz-foto', komnata: komnata, body: body}, location.origin);
  }

  // ПРОГУЛКА (владелец TG 3361): мягко пульсирующая точка на полу в другом конце комнаты — «сюда можно тапнуть»; человек тапнул
  // куда угодно и переместился — точки больше нет (понял). После перемещения — «Развернуться» (взгляд на 180°), сама гаснет через 2 с.
  var TOCHKA_KLYUCH = 'pokaz_tochka', ponyal = false, tochkaTam = null, tochka = null, tap = null, nazhal = null, razv = null, razvT = 0;
  try { ponyal = !!localStorage.getItem(TOCHKA_KLYUCH); } catch (e) {}
  var PO_EN = q.get('lang') === 'en';
  // EN: магазин не называем, но ссылку даём и в списке замены, и в подсказках предмета (владелец 14.12, TG 3472)
  if (PO_EN && typeof window.itemUrl === 'function') window.itemUrl = function (p) { return String((p && p.url) || ''); };
  // переводчик страницы подписывает эту ссылку «To shop» — держим «To the shop», как на остальных кнопках
  function kakKnopki() { document.querySelectorAll('a.mini.link').forEach(function (a) { if (a.textContent === 'To shop') a.textContent = 'To the shop'; }); }
  if (PO_EN && window.MutationObserver) new window.MutationObserver(kakKnopki).observe(document.body, {childList: true, subtree: true, characterData: true});
  function vProgulke() {
    return okno() && typeof VW !== 'undefined' && VW.mode === 'walk' && !!kadr && kadr.el.isConnected && !!kadr.el.clientWidth &&
      typeof LIVE !== 'undefined' && LIVE.state === 'ready' && !!LIVE.scene;
  }
  function naEkrane(cam, x, z, W, H) {                     // точка пола (метры) → место на кадре; позади камеры — null
    var m = cam.matrixWorld.elements;
    if ((x - m[12]) * -m[8] + (0 - m[13]) * -m[9] + (z - m[14]) * -m[10] <= 0) return null;
    var p = cam.position.clone().set(x, 0, z).project(cam);
    return {x: (p.x + 1) / 2 * W, y: (1 - p.y) / 2 * H};
  }
  function zanyato(x, y) {                                  // сантиметры комнаты: под мебелью (с запасом) встать нельзя
    return items.some(function (it) {
      if (/ков[её]р|картин|зеркал|штор|люстр|светильник/i.test(it.role)) return false;
      var k = skuOf(it) || {}, bokom = Math.abs(Math.round((+it.rot || 0) / 90)) % 2 === 1;
      var w = +it.w || +k.w || 60, d = +it.d || +k.d || 60;
      return Math.abs(x - it.x) < (bokom ? d : w) / 2 + 25 && Math.abs(y - it.y) < (bokom ? w : d) / 2 + 25;
    });
  }
  function vybratMesto() {                                  // самое дальнее свободное место пола, которое сейчас видно
    var v = allVariants()[cur], R = v && D.rooms_geo && D.rooms_geo[roomIdOf(v)];
    if (!R) return null;
    var cam = kadr.cam, W = kadr.el.clientWidth, H = kadr.el.clientHeight, r = kadr.el.getBoundingClientRect(), vse = [];
    for (var x = 40; x <= R.w - 40; x += 20) for (var y = 40; y <= R.d - 40; y += 20) {
      var e = !zanyato(x, y) && naEkrane(cam, x / 100, y / 100, W, H);
      if (e && e.x > 50 && e.x < W - 50 && e.y > 110 && e.y < H - 140) vse.push({x: x / 100, z: y / 100, ex: e.x, ey: e.y, d: Math.hypot(x / 100 - cam.position.x, y / 100 - cam.position.z)});
    }
    vse.sort(function (a, b) { return b.d - a.d; });
    for (var i = 0; i < vse.length && i < 30; i++) if (LIVE.scene.itemAt(r.left + vse[i].ex, r.top + vse[i].ey) < 0) return {x: vse[i].x, z: vse[i].z, komnata: roomIdOf(v)};
    return null;
  }
  function razvorot(pokazat) {
    if (!razv) {
      if (!pokazat) return;
      razv = document.createElement('div');
      razv.className = 'pokaz-razv';
      var b = document.createElement('button'), x = document.createElement('button');
      b.type = x.type = 'button';
      b.textContent = PO_EN ? '↻ Turn around' : '↻ Развернуться';
      x.textContent = '✕';
      x.setAttribute('aria-label', PO_EN ? 'Close' : 'Закрыть');
      b.onclick = function () { razvorot(false); if (LIVE.scene && LIVE.scene.turn) LIVE.scene.turn(180); };
      x.onclick = function () { razvorot(false); };
      razv.append(b, x);
      document.body.appendChild(razv);
    }
    clearTimeout(razvT);
    razv.classList.toggle('on', pokazat);
    if (pokazat) razvT = setTimeout(function () { razv.classList.remove('on'); }, 2000);
  }
  function peremestilsya() {
    if (!ponyal) { ponyal = true; try { localStorage.setItem(TOCHKA_KLYUCH, '1'); } catch (e) {} }
    razvorot(false);
    shag = {x: NaN, z: 0, t: Date.now()};
  }
  // «Развернуться» — в тот же кадр, когда шаг кончился (владелец TG 5705): смотрим на камеру в каждом кадре отрисовки, а не опросом
  // раз в 300 мс. Встала = два кадра подряд на одном месте; на ходу не предлагаем: шаг сам доворачивает взгляд по пути
  var shag = null;
  function kadrShag(cam) {
    if (!shag) return;
    var p = cam.position, stoit = shag.x === shag.x && Math.hypot(p.x - shag.x, p.z - shag.z) < 0.0005;
    shag.x = p.x; shag.z = p.z;
    if (!stoit && Date.now() - shag.t < 8000) return;
    shag = null;
    if (vProgulke() && uSteny()) razvorot(true);
  }
  // «РАЗВЕРНУТЬСЯ» — ТОЛЬКО У СТЕНЫ (владелец TG 6070/6275; советник, otvet-razvernutsya-05): впереди по взгляду (3 луча ±18°) ближе 1 м (тесная комната — 0,7 м), а сзади
  // ≥ 1,5 м и на 0,5 м дальше, чем впереди — иначе разворот ничего не даст. Стены — контур комнаты, как `sightCm` в lib/viewer3d/walk-start.ts. Пороги — правило
  // `tools/scout/rules/razvernutsya-u-steny.json` (вставляется сборкой); нет правила или позы — кнопки нет. Курс: 0 — к +y, 90 — к +x (как у вьюера).
  var RAZV = /*RAZV*/null;
  function luchDoSteny(poly, x, y, kurs) {
    var h = kurs * Math.PI / 180, dx = Math.sin(h), dy = Math.cos(h), best = Infinity;
    for (var i = 0; i < poly.length; i++) {
      var a = poly[i], b = poly[(i + 1) % poly.length], ex = b[0] - a[0], ey = b[1] - a[1], det = dx * ey - dy * ex;
      if (Math.abs(det) < 1e-9) continue;
      var t = ((a[0] - x) * ey - (a[1] - y) * ex) / det, k = ((a[0] - x) * dy - (a[1] - y) * dx) / det;
      if (t > 0 && k >= 0 && k <= 1 && t < best) best = t;
    }
    return best;
  }
  function uSteny() {
    var v = allVariants()[cur], R = v && D.rooms_geo && D.rooms_geo[roomIdOf(v)], sc = typeof LIVE !== 'undefined' && LIVE.scene, p = sc && sc.pose && sc.pose();
    if (!RAZV || !R || !p) return false;
    var poly = R.poly && R.poly.length > 2 ? R.poly : [[0, 0], [R.w, 0], [R.w, R.d], [0, R.d]], vperedi = Infinity, szadi = Infinity;
    RAZV.luchi_grad.forEach(function (d) {
      vperedi = Math.min(vperedi, luchDoSteny(poly, p.x, p.y, p.yaw + d));
      szadi = Math.min(szadi, luchDoSteny(poly, p.x, p.y, p.yaw + 180 + d));
    });
    var tesno = R.w * R.d / 10000 <= RAZV.tesno_m2;
    return vperedi < (tesno ? RAZV.vperedi_tesno_sm : RAZV.vperedi_sm) && szadi >= RAZV.szadi_min_sm && szadi >= vperedi + RAZV.szadi_bolshe_na_sm;
  }
  // Подпись стоит по центру точки, а точка бывает у самого края — на сколько px сдвинуть подпись, чтобы она осталась в кадре
  function sdvigPodpisi(x, w, ot, do_) { return Math.round(Math.max(ot + 8 - (x - w / 2), Math.min(0, do_ - 8 - (x + w / 2)))); }
  function progulka(sverhu) {   // sverhu — открыт «3D вид»: там не гуляют
    var est = vProgulke(), cam = est && kadr.cam;
    if (tap && (!est || Date.now() - tap.t > 4000)) tap = null;
    if (tap && Math.hypot(cam.position.x - tap.x, cam.position.z - tap.z) > 0.15) { tap = null; peremestilsya(); }
    var list = document.getElementById('sheet'), zakryt = !!list && list.classList.contains('open');   // список замены поверх кадра
    if (!est || zakryt || sverhu) razvorot(false);
    var vidno = est && !zakryt && !sverhu && !ponyal && VW.sel == null;
    if (vidno && (!tochkaTam || tochkaTam.komnata !== roomIdOf(allVariants()[cur]))) tochkaTam = vybratMesto();
    var e = vidno && tochkaTam && naEkrane(cam, tochkaTam.x, tochkaTam.z, kadr.el.clientWidth, kadr.el.clientHeight);
    if (!e || e.x < 10 || e.x > kadr.el.clientWidth - 10 || e.y < 70 || e.y > kadr.el.clientHeight - 60) { if (tochka) tochka.hidden = true; return; }
    if (!tochka) {
      tochka = document.createElement('div');
      tochka.className = 'pokaz-tochka';
      var i = document.createElement('i'), s = document.createElement('span');
      s.textContent = PO_EN ? 'Tap here to walk' : 'Сюда можно тапнуть';
      tochka.append(i, s);
      document.body.appendChild(tochka);
    }
    var r = kadr.el.getBoundingClientRect();
    tochka.hidden = false;
    tochka.style.left = Math.round(r.left + e.x) + 'px';
    tochka.style.top = Math.round(r.top + e.y) + 'px';
    var podpis_ = tochka.lastChild;
    podpis_.style.marginLeft = sdvigPodpisi(r.left + e.x, podpis_.offsetWidth, r.left, r.right) + 'px';
  }
  // тап по кадру (не поворот пальцем и не кнопка): запоминаем, где стояли, — сдвинулись после него, значит переместились
  addEventListener('pointerdown', function (e) {
    nazhal = e.isTrusted && vProgulke() && e.target.closest && e.target.closest('#shot') && !e.target.closest('button,a,.vcard') ? {x: e.clientX, y: e.clientY} : null;
  }, true);
  addEventListener('pointerup', function (e) {
    // тап по предмету (открыть «Заменить», выбрать) — не шаг: камеру после него двигает сама страница (`frameItem`), и «Развернуться» от этого не нужна (TG 6275)
    var naPredmete = typeof LIVE !== 'undefined' && LIVE.scene && LIVE.scene.itemAt && LIVE.scene.itemAt(e.clientX, e.clientY) >= 0;
    if (nazhal && !naPredmete && Math.hypot(e.clientX - nazhal.x, e.clientY - nazhal.y) < 10) tap = {t: Date.now(), x: kadr.cam.position.x, z: kadr.cam.position.z};
    nazhal = null;
  }, true);

  function fon() {
    var s = window.__vidyKvartiry && window.__vidyKvartiry.state(), top = !!(s && s.open && s.style !== 'walk');
    novye = novye.filter(function (sc) { var g = zemlya(sc); if (g) { sceny.push({sc: sc, g: g}); if (sceny.length > 3) sceny.shift(); } return !g; });
    sceny.forEach(function (x) {
      if (x.g.visible !== !top) x.g.visible = !top;
      if (top && x.sc.background) { x.fon = x.sc.background; x.sc.background = null; }
      else if (!top && x.fon) { x.sc.background = x.fon; x.fon = null; }
    });
    risovalki.forEach(function (r) {
      var p = r.domElement && r.domElement.parentNode;
      if (p && p.id === 'vkStage' && !r.pokazVpis) kryuchok(r);
      if (p && !r.pokazKadr && r.domElement.closest('#shot')) slushat(r);
      if (p && p.id === 'vkStage' && r.pokazTop !== top) { r.pokazTop = top; r.setClearColor(0x000000, top ? 0 : 1); }
    });
    knopki();
    progulka(top);
    var zum = document.getElementById('pokazZum');
    if (zum && zum.hidden === top) zum.hidden = !top;
    if (sverhuGotov()) {                                   // вошли во «3D вид» или сменился размер экрана — вписать заново
      var st = document.getElementById('vkStage'), kl = st.clientWidth + 'x' + st.clientHeight + '|' + vhod;
      if (kl !== klyuch) {
        klyuch = kl;
        var vse = document.getElementById('vkAll'); if (vse) vse.click();   // камера снова на всю квартиру, а не на комнату
        nadoVpisat = true;
      }
    }
    requestAnimationFrame(fon);
  }
  requestAnimationFrame(fon);

  // СКОЛЬКО ЗАГРУЖЕНО — оболочке: полоса и «N из M» вместо пустого экрана (владелец TG 3386). M известно до загрузки и не растёт
  // (TG 3408): это все модели расстановки — тем же расчётом, что берёт сцена; в «3D виде» — по всем комнатам, в «Интерьере» — по своей.
  var est = {}, spiski = {}, pct = 0, gvid = '', oshibka = false, MOD = /\.(glb|gltf)(\?|$)/;
  function spisokModeley() {
    if (!ready()) return [];
    var vse = want.vid === 'tur' || variantOf(want.komnata) < 0, kl = vse ? '*' : want.komnata;
    if (spiski[kl]) return spiski[kl];
    var moy = spiski[kl] = [];
    Promise.all([sceneModule(), rtMeshes()]).then(function (r) {
      var komnaty = {}, u = {};
      allVariants().forEach(function (v, i) { var id = roomIdOf(v); if (!komnaty[id] || i === cur) komnaty[id] = v; });   // по одному набору на комнату
      Object.keys(komnaty).forEach(function (id) {
        var v = komnaty[id], R = D.rooms_geo && D.rooms_geo[id];
        if (!R || (!vse && id !== kl)) return;
        r[0].sceneMeshUrls({room: trRoom3d(R), items: clone(v.items), decor: clone((v.decor || []).filter(in3dDecor)), base: location.href, runtimeMeshes: r[1], lite: isTouchUI()})
          .forEach(function (x) { u[new URL(x, document.baseURI).href] = 1; });
      });
      Array.prototype.push.apply(moy, Object.keys(u));
    }).catch(function () {});                               // не посчиталось — полоса без счёта
    return moy;
  }
  try { new PerformanceObserver(function (l) { l.getEntries().forEach(function (e) { if (MOD.test(e.name)) est[e.name] = 1; }); }).observe({type: 'resource', buffered: true}); } catch (e) {}
  document.addEventListener('webglcontextlost', function (e) { var p = e.target.parentNode; if (p && p.id === 'vkStage') oshibka = 'видеопамять отобрана (webglcontextlost)'; }, true);   // телефон отобрал видеопамять; причина строкой — в карточку ошибки оболочки (Z114)
  function gruz() {
    if (window.__preOnly) return;                           // «Загружаю…» — только когда вид просили
    if (want.vid === 'plan') {                              // планировка — не сцена: готова, когда страница открыла чертёж этой комнаты (плашка до этого — «Загружаю планировку…», TG 6268)
      var gp = ready() && shown === 'plan|' + want.komnata;
      window.parent.postMessage({type: 'gruz', vid: 'plan', komnata: want.komnata, pct: gp ? 100 : 40, gotovo: gp, oshibka: false}, location.origin);
      return;
    }
    var key = want.vid;
    if (key !== gvid) { gvid = key; pct = 0; oshibka = false; }
    var k = window.__vidyKvartiry, s = k && k.state(), l = document.getElementById('vkLoad'), done = false;
    if (s && s.open) {
      var vidno = l && getComputedStyle(l).display !== 'none';
      if (vidno && /Не удалось|Could not/.test(l.textContent)) oshibka = l.textContent.slice(0, 160);
      done = !vidno && s.ready && (want.vid !== 'tur' || s.style !== 'walk');
      // на телефоне две сцены сразу не держим: пока смотрят квартиру сверху, сцену окна комнаты освобождаем
      if (done && s.style !== 'walk' && typeof isTouchUI === 'function' && isTouchUI() && typeof LIVE !== 'undefined' && LIVE.scene && typeof liveDrop === 'function') liveDrop();
    } else if (want.vid === 'interyer' && okno() && typeof LIVE !== 'undefined') {
      // 3D комнаты выключилось не из-за устройства (не скачалось) — вместо схемы комнаты наша «не загрузилось» с «Повторить» (TG 3430)
      if (LIVE.ok === false && !/видеоконтекст|медленный кадр|программный рендер|webgl/i.test(String(LIVE.why))) oshibka = 'сцена комнаты не запустилась: ' + String(LIVE.why).slice(0, 140);
      else done = LIVE.ok === false || VW.mode !== 'walk' || (!!liveHere() && LIVE.state !== 'warming');
    }
    var vse = spisokModeley(), gotovy = vse.filter(function (u) { return est[u] || (window.__MC && window.__MC.seen && window.__MC.seen.has(u)); }).length;   // файлы с устройства в журнал загрузок не попадают — считаем и их
    var etap = !ready() ? 8 : vse.length ? 20 + 75 * gotovy / vse.length : 20;
    pct = done ? 100 : Math.min(97, Math.max(etap, pct + 0.4));
    window.parent.postMessage({type: 'gruz', vid: want.vid, komnata: want.komnata, pct: Math.round(pct), gotovo: done, oshibka: oshibka, n: gotovy, m: vse.length}, location.origin);
  }

  // «Планировка» у клиента — только смотреть (TG 3410): на чертеже ничего не нажимается, правка — у риелтора по его ссылке. Тап по
  // чертежу открывает его на весь экран тем же просмотром, что фото (щипок, крестик) — это всё, что делает нажатие (TG 3416).
  var SVOJSTVA = ['fill', 'fill-opacity', 'stroke', 'stroke-width', 'stroke-opacity', 'stroke-dasharray', 'stroke-linecap', 'stroke-linejoin', 'opacity',
    'display', 'visibility', 'font-family', 'font-size', 'font-weight', 'font-style', 'letter-spacing', 'text-anchor', 'dominant-baseline', 'paint-order', 'vector-effect'];
  function kartinkaPlana(svg) {                             // чертёж одной картинкой: оформление берём то, что видно на экране
    var c = svg.cloneNode(true), a = svg.querySelectorAll('*'), b = c.querySelectorAll('*');
    for (var i = 0; i < a.length; i++) {
      var cs = getComputedStyle(a[i]);
      for (var j = 0; j < SVOJSTVA.length; j++) b[i].style.setProperty(SVOJSTVA[j], cs.getPropertyValue(SVOJSTVA[j]));
    }
    var v = svg.viewBox.baseVal, fon = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    ['x', 'y', 'width', 'height'].forEach(function (k) { fon.setAttribute(k, v[k]); });
    fon.setAttribute('fill', '#fff');
    c.insertBefore(fon, c.firstChild);
    c.removeAttribute('style'); c.removeAttribute('class');
    c.setAttribute('width', 1600); c.setAttribute('height', Math.round(1600 * v.height / v.width));
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(c));
  }
  var pokupatel = !/^[A-Za-z0-9_-]{22}$/.test(q.get('k') || '');
  function tolkoSmotret() { document.documentElement.classList.toggle('pokaz-plan', pokupatel && want.vid === 'plan'); }
  tolkoSmotret();
  addEventListener('click', function (e) {
    // свои нажатия (show() закрывает окно комнаты крестиком) пропускаем: иначе на «Планировке» оставалось окно со схемой комнаты (TG 3430)
    if (!pokupatel || want.vid !== 'plan' || !e.isTrusted || pravka) return;   // в правке расстановки тап — выбор предмета, а не чертёж на весь экран
    if (e.target.closest && e.target.closest('#pokazPlanZum')) return;          // «+» и «−» приближения — свои кнопки, чертёж на весь экран не открывают
    e.preventDefault(); e.stopPropagation();
    if (pzGasit > Date.now()) return;                       // палец двигал чертёж или щипал — это не тап
    var svg = document.querySelector('#flatRooms > svg'), r = svg && (pzOkno() || svg).getBoundingClientRect();   // приближенный чертёж шире своего окна: тап считаем по окну
    if (!r || e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return;
    window.parent.postMessage({type: 'plan-kadr', url: kartinkaPlana(svg)}, location.origin);
  }, true);

  function ready() {
    var k = window.__vidyKvartiry;
    return !!(k && k.has() && typeof allVariants === 'function' && allVariants().length);
  }
  function variantOf(id) { return allVariants().findIndex(function (v) { return roomIdOf(v) === id; }); }

  function okno() { var s = document.getElementById('shot'); return !!s && s.classList.contains('on'); }

  // ——— «ПЛАНИРОВКА»: мебель на чертеже — показать/скрыть и подвинуть/повернуть (владелец TG 5699: «галочка показывать мебель, кнопка
  // изменить расстановку; логику перенеси с demo, дизайн оставь»). Кнопки — у оболочки (сообщение `plan-mebel`), здесь чертёж.
  // Правила места — общий слой страницы RASSTAVKA (`rsMove`, `rsRotateTo`, `rsRotate90`, `rsSnapAngle`): те же, что у перетаскивания
  // в /demo — сетка 5 см, прилипание к стене, предметы не наезжают друг на друга, у стены поворот заводит предмет внутрь комнаты.
  // Предмет плана связан с предметом комнаты (`items` варианта): двигаем на плане — то же место в 3D, и наоборот (`prSinhron`).
  var mebelVkl = true, pravka = false, kasalsya = false, vybran = null, tyanu = null, soobshil = null, podavit = false, NS = 'http://www.w3.org/2000/svg';
  function prDannye() {
    var P = typeof D !== 'undefined' && D && D.plan;
    return P && P.trFurn && P.trFurn.length && P.rooms && typeof rsMove === 'function' ? P : null;
  }
  function prKomId(f) { var s = String(f.kom || ''), i = s.indexOf(':'); return i < 0 ? '' : s.slice(i + 1); }
  function prKomnata(P, id) { return (P.rooms || []).filter(function (r) { return r.id === id; })[0] || null; }
  // Связь «по роли» (выключатель `plan_svyaz_po_roli` в tur-ekran.json, по умолчанию выкл., директор 17.12, ❓10): на /try мебель плана — расстановка нейросети,
  // а предметы комнаты — вариант каталога, и по месту они расходятся больше чем на 15 см (кровать 21 см) — связи не было, кнопок на «Планировке» тоже.
  // Здесь: предмет плана ↔ предмет комнаты ТОЙ ЖЕ роли («тумба прикроватная 2» = «тумба прикроватная»), пары берутся от самой близкой, порога расстояния нет.
  function prRol(s) { return String(s || '').toLowerCase().replace(/\s*\d+\s*$/, ''); }
  function prSvyazRoli(its, spisok, r) {                    // → для каждого предмета плана номер предмета комнаты или −1
    var pary = [], k = spisok.map(function () { return -1; });
    spisok.forEach(function (f, n) {
      var x = (f.c[0] - r.x) * 100, y = (f.c[1] - r.y) * 100, rol = f.flat ? 'ковёр' : prRol(f.type);
      its.forEach(function (it, j) { if (prRol(it.role) === rol) pary.push({n: n, j: j, d: Math.hypot(it.x - x, it.y - y)}); });
    });
    pary.sort(function (a, b) { return a.d - b.d || a.n - b.n || a.j - b.j; });
    var zj = {};
    pary.forEach(function (p) { if (k[p.n] >= 0 || zj[p.j]) return; k[p.n] = p.j; zj[p.j] = 1; });
    return k;
  }
  // предмет плана ↔ предмет комнаты: по порядку (так их кладёт сборка), а если по порядку не сходится — по ближайшему месту ≤ 15 см
  function prSvyaz(P) {
    if (P.trFurn.rsSvyaz) return;
    P.trFurn.rsSvyaz = true;
    var po = {}, poRoli = (window.__TOUR_EKRAN || {}).plan_svyaz_po_roli === true;
    P.trFurn.forEach(function (f) { f.rsK = -1; var id = prKomId(f); if (id) (po[id] = po[id] || []).push(f); });
    Object.keys(po).forEach(function (id) {
      var vi = variantOf(id), r = prKomnata(P, id); if (vi < 0 || !r) return;
      var its = allVariants()[vi].items || [], zanyat = {};
      if (poRoli) { var kk = prSvyazRoli(its, po[id], r); po[id].forEach(function (f, n) { f.rsK = kk[n]; }); return; }
      po[id].forEach(function (f, n) {
        var x = (f.c[0] - r.x) * 100, y = (f.c[1] - r.y) * 100;
        var dist = function (j) { return Math.hypot(its[j].x - x, its[j].y - y); };
        var svobodno = function (j) { return its[j] && !zanyat[j] && dist(j) <= 15; };
        var k = svobodno(n) ? n : -1;
        if (k < 0) its.forEach(function (it, j) { if (svobodno(j) && (k < 0 || dist(j) < dist(k))) k = j; });
        if (k >= 0) { zanyat[k] = 1; f.rsK = k; }
      });
    });
  }
  // предмет плана → как его видят правила расстановки: см от угла комнаты, поворот против часовой (как у `items`)
  function prPredmet(f, r) { return {x: (f.c[0] - r.x) * 100, y: (f.c[1] - r.y) * 100, rot: (360 - (f.rot || 0)) % 360, w: f.w * 100, d: f.d * 100, role: f.flat ? 'ковёр' : String(f.type || '')}; }
  function prSosedi(P, f, r) { var id = prKomId(f); return P.trFurn.filter(function (g) { return g !== f && prKomId(g) === id; }).map(function (g) { return prPredmet(g, r); }); }
  function prPostavit(f, cx, cy, rot) {                     // место предмета плана: данные и значок на экране
    f.c = [cx, cy]; f.rot = rot;
    if (typeof trFurnQuad === 'function') f.pts = trFurnQuad(f);
    if (f.node) f.node.setAttribute('transform', 'translate(' + cx + ' ' + cy + ') rotate(' + rot + ')');
  }
  function prSinhron(P) {                                   // план берёт место из комнаты: правки в 3D и сохранённые в браузере
    P.trFurn.forEach(function (f) {
      if (f.rsK < 0) return;
      var id = prKomId(f), vi = variantOf(id), r = prKomnata(P, id); if (vi < 0 || !r) return;
      var it = (variantItems(allVariants()[vi]) || [])[f.rsK]; if (!it) return;
      var cx = r.x + it.x / 100, cy = r.y + it.y / 100, rot = (360 - (it.rot || 0)) % 360;
      if (Math.abs(cx - f.c[0]) > 0.0011 || Math.abs(cy - f.c[1]) > 0.0011 || Math.abs(rot - (f.rot || 0)) > 0.01) prPostavit(f, cx, cy, rot);
    });
  }
  // комната — многоугольник (Г-образная, со срезом): предмет целиком внутри него, углы чуть втянуты, чтобы кромка стены не мешала
  function prVKomnate(r, p) {
    if (!r.poly || r.poly.length < 3 || typeof trInPoly !== 'function') return true;
    var a = p.rot * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), w = Math.max(0, p.w / 2 - 1), d = Math.max(0, p.d / 2 - 1);
    return [[-w, -d], [w, -d], [w, d], [-w, d]].every(function (q) {
      return trInPoly([r.x + (p.x + q[0] * c - q[1] * s) / 100, r.y + (p.y + q[0] * s + q[1] * c) / 100], r.poly);
    });
  }
  // СТЕНЫ, ПОРЯДОК И ИСТОРИЯ (владелец TG 5734/5736/5738/5740). Стены — контуры стен чертежа (`trWalls`) в см комнаты: предмет в них не заходит
  // и липнет к ближайшей; когда фокус снят — зазор, наложения, линия соседа (правила — общий слой RASSTAVKA, числа там же)
  var prStenyKesh = {}, prIst = [], prIstN = 0, prNach = null;
  function prSteny(P, r) {
    if (prStenyKesh[r.id]) return prStenyKesh[r.id];
    var X = r.w * 100 + 60, Y = r.d * 100 + 60;
    return (prStenyKesh[r.id] = (P.trWalls || []).map(function (w) {
      return (w.rings || []).map(function (Rg) { return Rg.map(function (p) { return [(p[0] - r.x) * 100, (p[1] - r.y) * 100]; }); });
    }).filter(function (rings) { return rings.some(function (Rg) { return Rg.some(function (p) { return p[0] > -60 && p[0] < X && p[1] > -60 && p[1] < Y; }); }); }));
  }
  function prSnimok(f) { return {c: [f.c[0], f.c[1]], rot: f.rot || 0}; }
  function prRazn(a, b) { return Math.abs(a.c[0] - b.c[0]) > 0.0005 || Math.abs(a.c[1] - b.c[1]) > 0.0005 || Math.abs(a.rot - b.rot) > 0.05; }
  // История: каждое действие человека (перенос, поворот, автопочинка) — один шаг; новое действие после «Назад» стирает «Вперёд»
  function prShag(f, bylo) {
    var stalo = prSnimok(f); if (!prRazn(bylo, stalo)) return;
    prIst.length = prIstN; prIst.push({f: f, bylo: bylo, stalo: stalo}); prIstN = prIst.length; prIstSost();
  }
  function prIstSost() { window.parent.postMessage({type: 'plan-istoriya', nazad: prIstN > 0, vpered: prIstN < prIst.length}, location.origin); }
  function prIdti(dir) {
    var k = dir < 0 ? prIstN - 1 : prIstN; if (k < 0 || k >= prIst.length) return;
    var s = prIst[k], to = dir < 0 ? s.bylo : s.stalo;
    prPostavit(s.f, to.c[0], to.c[1], to.rot); prSohranit(s.f);
    prIstN = dir < 0 ? k : k + 1; vybran = s.f; prRis(); prIstSost();
  }
  function prNapravl(lin, r) {                              // тонкая направляющая: к какой линии соседа притянет, пока тянем
    var s = prSvg(), g = document.querySelector('[data-pokaz-guide]');
    if (!lin || !lin.length || !s || !r) { if (g) g.remove(); return; }
    if (!g || g.parentNode !== s) { if (g) g.remove(); g = prUzel('g', {'data-pokaz-guide': '1', 'pointer-events': 'none'}, s); }
    while (g.firstChild) g.removeChild(g.firstChild);
    lin.forEach(function (l) {
      var v = (l.os === 'x' ? r.x : r.y) + l.v / 100, a = (l.os === 'x' ? r.y : r.x) + (l.a - 12) / 100, b = (l.os === 'x' ? r.y : r.x) + (l.b + 12) / 100;
      prUzel('line', l.os === 'x' ? {x1: v, x2: v, y1: a, y2: b} : {y1: v, y2: v, x1: a, x2: b},
        g).setAttribute('style', 'stroke:#2f7bd9;stroke-width:1.5;stroke-dasharray:5 3;vector-effect:non-scaling-stroke');
    });
  }
  // «Фокус снят» с предмета: чиним наезд и вход в стену, равняем, липнем к стене (одним шагом истории)
  function prPochinit(f) {
    var P = prDannye(), r = P && f && prKomnata(P, prKomId(f)); if (!r || f.rsK < 0) return;
    var ad = prPredmet(f, r), R = {w: r.w * 100, d: r.d * 100}, bylo = prSnimok(f), res = rsTidy(ad, prSosedi(P, f, r), prSteny(P, r), R);
    if (!res.ok || (Math.abs(res.x - ad.x) < 0.05 && Math.abs(res.y - ad.y) < 0.05)) return;
    prPostavit(f, r.x + res.x / 100, r.y + res.y / 100, f.rot); prSohranit(f); prShag(f, bylo);
  }
  function prSvg() { return document.querySelector('#flatRooms > svg'); }
  function prTochka(e) {                                    // нажатие → метры чертежа
    var s = prSvg(), m = s && s.getScreenCTM(); if (!m) return null;
    var p = s.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
    return p.matrixTransform(m.inverse());
  }
  function prSohranit(f) {                                  // новое место — в расстановку комнаты: оттуда его берёт 3D и сохранение в браузере
    var P = prDannye(), id = prKomId(f), vi = variantOf(id), r = P && prKomnata(P, id);
    if (!r || vi < 0 || f.rsK < 0) return false;
    if (vi !== cur) pickVariant(vi);
    if (!items[f.rsK]) return false;
    if (typeof histOf === 'function' && histOf().at < 0) histPush();   // первый шаг истории — как было
    var ad = prPredmet(f, r), it = items[f.rsK];
    it.x = ad.x; it.y = ad.y; it.rot = ad.rot;
    histPush();
    return true;
  }
  function prSostav() {                                     // оболочке: на плане есть что двигать — тогда у неё появляются кнопки
    if (!ready()) return;
    var P = prDannye(), est = false;
    if (P) { prSvyaz(P); est = P.trFurn.some(function (f) { return f.rsK >= 0; }); }
    if (est === soobshil) return;
    soobshil = est;
    window.parent.postMessage({type: 'plan-sostav', est: est}, location.origin);
  }
  function prVid() { var P = prDannye(); if (P && ready()) { prSvyaz(P); prSinhron(P); } prSostav(); }
  function prVybrat(f) { var prev = vybran; vybran = f; if (prev && prev !== f) prPochinit(prev); prRis(); }   // с предмета снят фокус — порядок (TG 5736)
  function prUzel(t, a, p) { var e = document.createElementNS(NS, t); for (var k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; }
  // рамка выбранного предмета, кружок поворота на любой угол и стрелки ±90° под ним
  function prRis() {
    var kn = document.getElementById('pokazRot'), s = prSvg(), f = vybran, g = document.querySelector('[data-pokaz-sel]');
    if (!pravka || !f || !s || !f.node || !f.node.isConnected) { if (g) g.remove(); if (kn) kn.hidden = true; return; }
    var px = (s.getScreenCTM() || {a: 1}).a || 1, ot = 4 / px;
    if (g && (g.rsF !== f || g.parentNode !== s)) { g.remove(); g = null; }
    if (!g) {                                               // рамка и кружок строятся один раз на выбор; при движении меняются только положение и поворот
      g = prUzel('g', {'data-pokaz-sel': '1'}, s); g.rsF = f;
      prUzel('rect', {rx: 3 / px, fill: 'none', stroke: '#b06a48', 'stroke-width': 2, 'stroke-dasharray': '6 4', 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none'}, g);
      var h = prUzel('g', {'data-pokaz-ruchka': '1', style: 'cursor:grab'}, g);
      prUzel('circle', {r: 14, fill: 'transparent'}, h);                 // зона нажатия крупнее значка — палец
      prUzel('circle', {r: 9, fill: '#b06a48', stroke: '#fff', 'stroke-width': 2}, h);
      prUzel('path', {d: 'M-4 1a4 4 0 1 0 1.6-3.2M-2.4-4.4v2.4h2.4', fill: 'none', stroke: '#fff', 'stroke-width': 1.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'pointer-events': 'none'}, h);
      g.rsRot = h;
      // ручка «перетащить» — крестик из стрелок, крупнее кружка поворота (владелец TG 6084: на телефоне мелкий предмет пальцем не попасть, тянем за ручку)
      var m = prUzel('g', {'data-pokaz-peretyan': '1', style: 'cursor:grab'}, g);
      prUzel('circle', {r: 22, fill: 'transparent'}, m);
      prUzel('circle', {r: 13, fill: '#b06a48', stroke: '#fff', 'stroke-width': 2}, m);
      prUzel('path', {d: 'M0-7.5V7.5M-7.5 0H7.5M0-7.5l-2.6 2.6M0-7.5l2.6 2.6M0 7.5l-2.6-2.6M0 7.5l2.6-2.6M-7.5 0l2.6-2.6M-7.5 0l2.6 2.6M7.5 0l-2.6-2.6M7.5 0l-2.6 2.6', fill: 'none', stroke: '#fff', 'stroke-width': 1.6, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'pointer-events': 'none'}, m);
      g.rsPer = m;
    }
    g.setAttribute('transform', 'translate(' + f.c[0] + ' ' + f.c[1] + ') rotate(' + f.rot + ')');
    var rc = g.firstChild; rc.setAttribute('x', -f.w / 2 - ot); rc.setAttribute('y', -f.d / 2 - ot); rc.setAttribute('width', f.w + 2 * ot); rc.setAttribute('height', f.d + 2 * ot);
    g.rsRot.setAttribute('transform', 'translate(' + (f.w / 2 + ot) + ' ' + (-f.d / 2 - ot) + ') rotate(' + -f.rot + ') scale(' + 1 / px + ')');
    g.rsPer.setAttribute('transform', 'translate(' + (-f.w / 2 - ot) + ' ' + (-f.d / 2 - ot) + ') rotate(' + -f.rot + ') scale(' + 1 / px + ') translate(-9 -9)');   // у левого верхнего угла рамки, чуть наружу
    prKnopki();
  }
  function prKnopki() {
    var f = vybran, kn = document.getElementById('pokazRot');
    if (!kn) {
      kn = document.createElement('div'); kn.id = 'pokazRot';
      [['↺', 1, 'Повернуть налево', 'Rotate left'], ['↻', -1, 'Повернуть направо', 'Rotate right']].forEach(function (x) {
        var b = document.createElement('button'); b.type = 'button'; b.textContent = x[0]; b.dataset.ru = x[2]; b.dataset.en = x[3];
        b.onclick = function () { prPovernut90(x[1]); };
        kn.appendChild(b);
      });
      document.body.appendChild(kn);
    }
    [].forEach.call(kn.children, function (b) { b.setAttribute('aria-label', en() ? b.dataset.en : b.dataset.ru); });
    if (!f || !f.node || !f.node.isConnected || tyanu) { kn.hidden = true; return; }
    var r = f.node.getBoundingClientRect(), niz = r.bottom + 10, w = window.innerHeight;
    kn.hidden = false;
    kn.style.left = Math.max(60, Math.min(window.innerWidth - 60, r.left + r.width / 2)) + 'px';
    kn.style.top = (niz + 52 > w - 70 ? Math.max(8, r.top - 54) : niz) + 'px';
  }
  function prPovernut90(dir) {
    var f = vybran, P = prDannye(), r = f && P && prKomnata(P, prKomId(f)); if (!r) return;
    var ad = prPredmet(f, r), R = {w: r.w * 100, d: r.d * 100}, bylo = prSnimok(f), res = rsRotate90(ad, R, dir);
    res = res && prVStene(P, r, R, res, ad, 30);
    if (!res || !prVKomnate(r, {x: res.x, y: res.y, rot: res.rot, w: ad.w, d: ad.d})) return;
    prPostavit(f, r.x + res.x / 100, r.y + res.y / 100, (360 - res.rot) % 360);
    prSohranit(f); prShag(f, bylo); prRis();
  }
  // Место {x,y,rot} в стене? — сдвигаем к ближайшему не в стене (не дальше lim см); null — негде (повернуть/сдвинуть нельзя)
  function prVStene(P, r, R, m, ad, lim) {
    var fr = rsNearestFree({x: m.x, y: m.y, rot: m.rot == null ? ad.rot : m.rot, w: ad.w, d: ad.d, role: ad.role}, [], prSteny(P, r), R, -1);
    if (!fr || Math.hypot(fr.x - m.x, fr.y - m.y) > lim) return null;
    return {x: fr.x, y: fr.y, rot: m.rot == null ? ad.rot : m.rot};
  }
  function prNachat(e, f, povorot) {
    var P = prDannye(), r = P && prKomnata(P, prKomId(f)), p = prTochka(e); if (!r || !p) return;
    podavit = false;
    tyanu = {id: e.pointerId, povorot: povorot, f: f, r: r, sdvinul: false, x0: e.clientX, y0: e.clientY, dx: p.x - f.c[0], dy: p.y - f.c[1],
      a0: Math.atan2(p.y - f.c[1], p.x - f.c[0]) * 180 / Math.PI, rot0: prPredmet(f, r).rot, bylo: prSnimok(f)};
    try { e.target.setPointerCapture(e.pointerId); } catch { /* без захвата — события идут как обычно */ }
    e.preventDefault(); e.stopPropagation();
    prVybrat(f);
  }
  function prDvigat(e) {
    var t = tyanu; if (!t || e.pointerId !== t.id) return;
    e.preventDefault();
    if (!t.sdvinul && Math.hypot(e.clientX - t.x0, e.clientY - t.y0) < 6) return;     // тап, а не перетаскивание
    var p = prTochka(e), P = prDannye(), f = t.f, r = t.r; if (!p || !P) return;
    var ad = prPredmet(f, r), R = {w: r.w * 100, d: r.d * 100};
    if (t.povorot) {                                        // кружок: угол от центра предмета, шаг 5° и притяжение к 0/90/180/270 — как на /demo
      var da = Math.atan2(p.y - f.c[1], p.x - f.c[0]) * 180 / Math.PI - t.a0;
      da = da > 180 ? da - 360 : da < -180 ? da + 360 : da;
      var res = rsRotateTo(ad, R, rsSnapAngle(t.rot0 - da));
      res = res && prVStene(P, r, R, res, ad, 30);              // поворот не заводит предмет в стену: сдвигается от неё
      if (res && prVKomnate(r, {x: res.x, y: res.y, rot: res.rot, w: ad.w, d: ad.d})) { t.sdvinul = true; prPostavit(f, r.x + res.x / 100, r.y + res.y / 100, (360 - res.rot) % 360); }
    } else {
      var mv = rsMove(ad, prSosedi(P, f, r), R, (p.x - t.dx - r.x) * 100, (p.y - t.dy - r.y) * 100);
      t.sdvinul = true;
      mv = prVStene(P, r, R, {x: mv.x, y: mv.y, rot: ad.rot}, ad, 30);    // у стены скользит вдоль неё, в стену не заходит
      if (mv && prVKomnate(r, {x: mv.x, y: mv.y, rot: ad.rot, w: ad.w, d: ad.d})) {
        prPostavit(f, r.x + mv.x / 100, r.y + mv.y / 100, f.rot);
        var al = rsAlign({x: mv.x, y: mv.y, rot: ad.rot, w: ad.w, d: ad.d, role: ad.role}, prSosedi(P, f, r), prSteny(P, r), R, undefined, -1);
        prNapravl(al.guides, r);                                // к какой линии соседа притянет, когда отпустим
      }
    }
    prRis();
  }
  function prKonec(e) {
    var t = tyanu; if (!t || e.pointerId !== t.id) return;
    tyanu = null;
    prNapravl(null);
    if (t.sdvinul) {
      podavit = true; setTimeout(function () { podavit = false; }, 60);   // клик, что мышь шлёт следом, гасим; палец его не шлёт — флаг не должен съесть следующий тап
      var P = prDannye(), r = t.r, f = t.f;
      if (P && !t.povorot) {                                  // отпустили: притянуло к линии соседа (если ближе порога) и прилипло к стене
        var ad = prPredmet(f, r), R = {w: r.w * 100, d: r.d * 100}, S = prSteny(P, r), others = prSosedi(P, f, r);
        var al = rsAlign(ad, others, S, R, undefined, -1), me = {x: al.x, y: al.y, rot: ad.rot, w: ad.w, d: ad.d, role: ad.role};
        var st = rsStick(me, S, undefined, function (x, y) { return rsFreeAt(me, x, y, [], S, R, -1); });
        prPostavit(f, r.x + st.x / 100, r.y + st.y / 100, f.rot);
      }
      prSohranit(f); prShag(f, t.bylo);
    }
    prRis();
  }
  function prRezhim(mebel, hochu) {                         // от оболочки: галочка «Показывать мебель» и кнопка «Изменить расстановку»
    mebelVkl = mebel;
    document.documentElement.classList.toggle('pokaz-bez-mebeli', !mebel);
    var nado = !!(hochu && mebel && want.vid === 'plan' && prDannye());
    if (nado !== pravka) {
      pravka = nado; tyanu = null; kasalsya = false;
      document.documentElement.classList.toggle('pokaz-pravka', pravka);
      if (pravka) {
        var P = prDannye(); prSvyaz(P); prSinhron(P); prSledit();
        prStenyKesh = {}; prIst = []; prIstN = 0; prNach = new Map();                   // новая правка — история с нуля; исходное место — для итога «Готово»
        P.trFurn.forEach(function (g) { if (g.rsK >= 0) prNach.set(g, prSnimok(g)); });
        prIstSost();
      }
      prVybrat(null);
      if (!pravka) prItogi();
    }
    prSostav();
  }
  // «Готово»: что изменилось за правку — оболочка покажет «Вы изменили планировку» и «Посмотреть в 3D» в комнату, где изменений больше всего
  function prItogi() {
    var P = prDannye(); if (!P || !prNach) return;
    var kol = {}, vsego = 0, luchshaya = null;
    P.trFurn.forEach(function (g) {
      var b = prNach.get(g);
      if (b && g.rsK >= 0 && prRazn(b, prSnimok(g))) { var id = prKomId(g); kol[id] = (kol[id] || 0) + 1; vsego++; if (!luchshaya || kol[id] > kol[luchshaya]) luchshaya = id; }
    });
    prNach = null;
    if (vsego) window.parent.postMessage({type: 'plan-gotovo', vsego: vsego, komnata: luchshaya, kol: kol}, location.origin);
  }
  document.addEventListener('keydown', function (e) {       // ПК: Ctrl+Z — назад, Ctrl+Shift+Z / Ctrl+Y — вперёд
    if (!pravka || !(e.ctrlKey || e.metaKey) || e.altKey) return;
    var k = String(e.key).toLowerCase();
    if (k !== 'z' && k !== 'y' && k !== 'я' && k !== 'н') return;
    e.preventDefault(); prIdti(k === 'y' || k === 'н' || e.shiftKey ? 1 : -1);
  });
  document.addEventListener('pointerdown', function (e) {
    if (!pravka || want.vid !== 'plan' || !e.target || !e.target.closest) return;
    if (!kasalsya) { kasalsya = true; window.parent.postMessage({type: 'plan-kasanie'}, location.origin); }   // первое касание — подсказка «Перетащите…» больше не нужна (подсказка закрывала подпись комнаты на телефоне)
    if (e.target.closest('#pokazRot')) return;
    var P = prDannye(), n = e.target.closest('[data-furn]'), ruchka = e.target.closest('[data-pokaz-ruchka]'), per = e.target.closest('[data-pokaz-peretyan]');
    if (pzTochki.size) return;                              // чертёж щиплют/двигают другим пальцем — предмет не хватаем
    if (ruchka && vybran) return prNachat(e, vybran, true);
    if (per && vybran) return prNachat(e, vybran, false);   // за ручку «перетащить» — предмет идёт за пальцем с тем же сдвигом
    var f = n && P && P.trFurn.filter(function (x) { return x.node === n; })[0];
    if (f && f.rsK >= 0) return prNachat(e, f, false);
    if (!pzNado()) prVybrat(null);                          // на «Планировке» покупателя пустое место может быть началом сдвига чертежа: фокус снимает тап (pzKonec)
  }, true);
  document.addEventListener('pointermove', prDvigat, {passive: false});
  document.addEventListener('pointerup', prKonec);
  document.addEventListener('pointercancel', prKonec);
  document.addEventListener('click', function (e) { if (podavit) { podavit = false; e.stopPropagation(); e.preventDefault(); } }, true);   // после перетаскивания не показываем название
  addEventListener('resize', function () { if (pravka) prRis(); });
  var prSledim = false;
  function prSledit() {                                     // страница перерисовала чертёж (например, сменился язык) — рамку выбора ставим заново
    var b = document.getElementById('flatRooms');
    if (prSledim || !b) return;
    prSledim = true;
    new MutationObserver(function () { if (pravka) prRis(); }).observe(b, {childList: true});
  }

  // ——— «ПЛАНИРОВКА»: приближение и сдвиг чертежа (владелец TG 6084–6089). «+» и «−» — как в «3D виде»; приближение не больше чем вдвое
  // (на экране половина плана), не меньше исходного; приближено — чертёж двигается одним пальцем по пустому месту (в правке по предмету
  // и его ручке двигается предмет, не чертёж); щипок двумя пальцами и колесо мыши — тот же предел. Двигаем рамку `#flatRooms` (CSS):
  // сам чертёж и его снимок для «на весь экран» не меняются, предметы и их ручки считают место по `getScreenCTM` — масштаб им не мешает.
  var PZ_MAX = 2, PZ_SHAG = 1.25, pz = {k: 1, x: 0, y: 0}, pzTochki = new Map(), pzG = null, pzGasit = 0;
  function pzOkno() { var b = document.getElementById('flatRooms'); return b && b.closest('.pg-win'); }   // рамка нашего чертежа (рамок `.pg-win` на странице несколько)
  function pzNado() { return pokupatel && want.vid === 'plan' && q.get('chist') !== '1'; }
  function pzPrimenit() {
    var b = document.getElementById('flatRooms'), o = pzOkno();
    if (!b || !o) return;
    var w = o.clientWidth, h = o.clientHeight;
    pz.k = Math.min(PZ_MAX, Math.max(1, pz.k));
    if (pz.k < 1.001) { pz.k = 1; pz.x = pz.y = 0; }
    pz.x = Math.min(0, Math.max(w * (1 - pz.k), pz.x)); pz.y = Math.min(0, Math.max(h * (1 - pz.k), pz.y));
    b.style.transformOrigin = '0 0';
    b.style.transform = pz.k === 1 ? '' : 'translate(' + pz.x + 'px,' + pz.y + 'px) scale(' + pz.k + ')';
    o.classList.toggle('pokaz-pz', pz.k > 1);
    var zum = document.getElementById('pokazPlanZum');
    if (zum) { zum.children[0].disabled = pz.k >= PZ_MAX - 0.001; zum.children[1].disabled = pz.k <= 1.001; }
    if (pravka) prRis();
  }
  function pzMasshtab(nk, px, py) {                         // приблизить к точке (px, py) окна: она остаётся на месте
    nk = Math.min(PZ_MAX, Math.max(1, nk));
    pz.x = px - (px - pz.x) * nk / pz.k; pz.y = py - (py - pz.y) * nk / pz.k; pz.k = nk;
    pzPrimenit();
  }
  function pzObnovit() {                                    // вкладка сменилась: кнопки только на «Планировке»; ушли — масштаб снова 1
    var zum = document.getElementById('pokazPlanZum'), nado = pzNado();
    if (nado && !zum && document.body) {
      zum = document.createElement('div'); zum.id = 'pokazPlanZum';
      [['+', PZ_SHAG], ['−', 1 / PZ_SHAG]].forEach(function (x) {
        var b = document.createElement('button'); b.type = 'button'; b.textContent = x[0]; b.setAttribute('aria-label', x[0]);
        b.onclick = function () { var o = pzOkno(); if (o) pzMasshtab(pz.k * x[1], o.clientWidth / 2, o.clientHeight / 2); };
        zum.appendChild(b);
      });
      document.body.appendChild(zum);
    }
    if (zum) zum.hidden = !nado;
    if (!nado && pz.k !== 1) { pz.k = 1; pz.x = pz.y = 0; }
    pzPrimenit(); pzSledit();
  }
  var pzSledim = false;
  function pzSledit() {                                     // страница перерисовала окно чертежа (комната, язык) — масштаб ставим заново
    var s = document.getElementById('screen-plan');
    if (pzSledim || !s) return;
    pzSledim = true;
    new MutationObserver(function () { var b = document.getElementById('flatRooms'); if (b && pz.k > 1 && !b.style.transform) pzPrimenit(); }).observe(s, {childList: true, subtree: true});
  }
  function pzVOkne(e) {
    var o = pzOkno(), r = o && o.getBoundingClientRect();
    return !!r && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
  }
  function pzStart() {                                      // опорные значения жеста: один палец — сдвиг, два — щипок
    var t = Array.from(pzTochki.values()), o = pzOkno(), r = o && o.getBoundingClientRect();
    if (!t.length || !r) { pzG = null; return; }
    var a = t[0], c = t[1];
    pzG = {k0: pz.k, x0: pz.x, y0: pz.y, dvizh: !!(pzG && pzG.dvizh), l: r.left, t: r.top,
      ax: c ? (a.x + c.x) / 2 : a.x, ay: c ? (a.y + c.y) / 2 : a.y, d0: c ? Math.hypot(a.x - c.x, a.y - c.y) || 1 : 0, dva: !!c};
  }
  document.addEventListener('pointerdown', function (e) {
    if (!pzNado() || tyanu || !pzVOkne(e) || (e.target.closest && e.target.closest('#pokazRot,#pokazPlanZum'))) return;
    if (!pzTochki.size) pzG = null;
    pzTochki.set(e.pointerId, {x: e.clientX, y: e.clientY});
    pzStart();
  }, true);
  document.addEventListener('pointermove', function (e) {
    var tk = pzTochki.get(e.pointerId); if (!tk || !pzG || tyanu) return;
    tk.x = e.clientX; tk.y = e.clientY;
    var t = Array.from(pzTochki.values()), a = t[0], c = t[1], g = pzG;
    if (g.dva && c) {                                       // щипок: расстояние между пальцами — масштаб, середина — сдвиг
      var mx = (a.x + c.x) / 2 - g.l, my = (a.y + c.y) / 2 - g.t, nk = Math.min(PZ_MAX, Math.max(1, g.k0 * Math.hypot(a.x - c.x, a.y - c.y) / g.d0));
      pz.x = mx - (g.ax - g.l - g.x0) * nk / g.k0; pz.y = my - (g.ay - g.t - g.y0) * nk / g.k0; pz.k = nk;
      g.dvizh = true; pzPrimenit(); e.preventDefault(); return;
    }
    if (g.dva) return;                                      // второй палец поднят — продолжаем, только когда начнём заново
    var dx = e.clientX - g.ax, dy = e.clientY - g.ay;
    if (!g.dvizh && Math.hypot(dx, dy) < 8) return;         // меньше 8 px — ещё тап
    g.dvizh = true;
    if (pz.k > 1) { pz.x = g.x0 + dx; pz.y = g.y0 + dy; pzPrimenit(); e.preventDefault(); }
  }, {passive: false, capture: true});
  function pzKonec(e) {
    if (!pzTochki.has(e.pointerId)) return;
    pzTochki.delete(e.pointerId);
    var bylDvizh = !!(pzG && pzG.dvizh), bylTap = !!pzG && !pzG.dvizh && !pzG.dva;
    if (pzTochki.size) { pzG = null; pzStart(); if (pzG) { pzG.dvizh = true; } return; }   // остался один палец после щипка: новый сдвиг с этого места
    pzG = null;
    if (bylDvizh) pzGasit = Date.now() + 400;               // и «клик», что браузер шлёт следом, на чертёж на весь экран не открывает
    else if (bylTap && pravka && e.type === 'pointerup' && pzVOkne(e)) prVybrat(null);   // тап по пустому месту — фокус с предмета снят
  }
  document.addEventListener('pointerup', pzKonec, true);
  document.addEventListener('pointercancel', pzKonec, true);
  document.addEventListener('wheel', function (e) {         // ПК: колесо — те же «+/−» к точке под курсором
    if (!pzNado() || !pzVOkne(e)) return;
    e.preventDefault();
    var o = pzOkno(), r = o.getBoundingClientRect();
    pzMasshtab(pz.k * Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, {passive: false, capture: true});
  addEventListener('resize', pzPrimenit);
  document.addEventListener('DOMContentLoaded', pzObnovit);

  // «3D вид» — только смотреть снаружи на всю квартиру: крутить и приближать можно, тап по комнате ничего не делает (TG 3397).
  var modul;
  Object.defineProperty(window, 'RemlabScene', {configurable: true, get: function () { return modul; }, set: function (M) {
    modul = M && M.createFlatScene ? Object.assign({}, M, {createFlatScene: function (cv, o) {
      var s = M.createFlatScene(cv, o);
      s.pickRoom = function () { return null; };
      s.zoom = function (d) { masshtab(Math.exp(-d / 1500)); };   // щипок и колесо — в тех же пределах, что кнопки
      return s;
    }}) : M;
  }});

  function show() {
    var key = want.vid + '|' + want.komnata;
    if (window.__preOnly || key === shown || !ready()) return;   // подгрузка без сцены: окна комнаты и «3D вида» не открываем
    shown = key;
    here = want.komnata;                                   // свою же смену комнаты оболочке не докладываем
    var k = window.__vidyKvartiry, i = variantOf(want.komnata);
    if (want.vid === 'plan') {                              // планировка — сама страница: чертёж с мебелью на языке показа
      if (k.state().open) k.close();
      if (okno()) document.getElementById('shotx').click();
      prVid();                                              // мебель на чертеже — как сейчас в комнатах (правки в 3D) и есть ли что двигать
      return;
    }
    if (want.vid === 'tur') { vhod++; return void k.open('axon'); }   // кукольный домик: крутить и смотреть (TG 3356)
    if (i < 0) return void k.open('walk', want.komnata || undefined);   // без товаров окна комнаты нет — идём прогулкой
    if (k.state().open) k.close();
    vwOpenVariant(i);
    vwMode('walk');
  }

  // замена товара и отделка — функциями самой страницы, теми же, что у её кнопки «Заменить» и раздела отделки
  var zamena = [], otdelka = [], spisok = false, foto = '';
  // ПОЛ ВЫБРАЛИ — КАМЕРА СМОТРИТ НА ПОЛ (владелец TG 6071/6090, Д2): из текущей точки, без перехода — взгляд опускается плавно до −52° (предел — движка).
  // Замена товара наводится сама (`frameItem` страницы по `LIVE.focus`, demo-15 п.2); стены видны и так — для них взгляд не меняем.
  var PITCH_POL = -52;
  function vzglyadNaPol(gid) {
    var g = typeof devGroups === 'function' && devGroups().find(function (x) { return x.id === gid; });
    if (!g || g.kind !== 'flooring' || want.vid !== 'interyer') return;
    setTimeout(function () {
      var sc = typeof LIVE !== 'undefined' && LIVE.scene, p = sc && sc.pose && sc.pose();
      if (!p || !sc.look || typeof VW === 'undefined' || VW.mode !== 'walk' || p.pitch <= PITCH_POL) return;
      var ostalos = (p.pitch - PITCH_POL) / 0.18, n = 12, i = 0;   // `look(0, dy)`: наклон −= dy × 0,18 — сдвигаем за 12 шагов
      (function shag() { sc.look(0, ostalos / n); if (++i < n && LIVE.scene === sc) setTimeout(shag, 35); })();
      VW.free = true; if (typeof vwCamsUi === 'function') vwCamsUi();   // камера ушла с точки ракурса — как после `frameItem`
    }, 450);   // после того как шторка уехала вниз и сцена приняла пол
  }
  function zamenit(d) {
    var i = variantOf(d.komnata);
    if (i < 0) return false;
    vwOpenVariant(i);
    zapomnit();                                             // как было до первой замены
    var it = items.find(function (x) { return baseRole(x.role) === d.tip; });
    var p = (byRoom(D.feeds, d.tip) || []).find(function (x) { return String(x.msid) === String(d.msid); });
    if (!it || !p) return false;
    sel = it;
    return tryOn(p) !== false;
  }
  function gruppy() {
    if (typeof devGroups !== 'function') return [];
    return devGroups().filter(function (g) { return g.kind === 'flooring' || g.kind === 'walls'; }).map(function (g) {
      return {id: g.id, kind: g.kind, vybrano: (devPick(g) || {}).id, variants: g.variants.map(function (v) {
        var m = v.material || {};
        return {id: v.id, name: (en() && v.name_en) || v.name, hex: m.colorHex || null, img: m.previewUrl ? new URL(m.previewUrl, document.baseURI).href : null};
      })};
    });
  }

  addEventListener('message', function (e) {
    var d = e.data;
    if (e.origin !== location.origin || e.source !== window.parent || !d) return;
    if (d.type === 'zamena') zamena.push(d);
    else if (d.type === 'otdelka') otdelka.push(d);
    else if (d.type === 'komnata') { if (typeof mcPrio === 'function') mcPrio(d.id); }   // сменили комнату (в том числе под «Фото») — её модели качаем первыми
    else if (d.type === 'foto') foto = String(d.komnata || '');          // боевой тур: снимает сама страница
    else if (d.type === 'snimok') zakazFoto(String(d.komnata || ''));    // показ: расстановку и камеру — оболочке
    else if (d.type === 'podbor') podbor = {komnata: String(d.komnata || ''), msid: String(d.msid || ''), popytki: 0};
    else if (d.type === 'plan-mebel') prRezhim(d.mebel !== false, !!d.pravka);
    else if (d.type === 'plan-istoriya-do') prIdti(d.dir < 0 ? -1 : 1);
    else if (d.type === 'vid') {
      want = {vid: String(d.vid || 'interyer'), komnata: String(d.komnata || '')};
      if (typeof mcPrio === 'function') mcPrio(want.komnata);   // выбранная комната — первая в очереди моделей (TG 6268)
      if (want.vid !== 'plan' && pravka) prRezhim(mebelVkl, false);   // ушли с «Планировки» — правка закрыта
      preOtpustit();                                      // человек ушёл с «Фото» — теперь строим сцену
      if (d.snova) shown = '';                            // нажали вкладку — вернуть этот вид, даже если поверх него фото
      tolkoSmotret();
      pzObnovit();                                        // «+/−» чертежа — только на «Планировке»
      show();
      gruz();                                           // загрузка на экране сразу, без вида прежней сцены
    }
  });

  // Панель /demo у выделенного предмета меняет товар прямо в 3D — оболочке докладываем, чтобы колонка и сумма не врали.
  var sostav = {kom: null, msid: []}, vydelen = false, panel = false;
  function sverit() {
    var v = allVariants()[cur];
    if (!v || typeof vwItemAt !== 'function') return;
    var kom = roomIdOf(v), n = items.length + (v.decor || []).length, byl = sostav.kom === kom ? sostav.msid : [], stal = [];
    for (var i = 0; i < n; i++) {
      var it = vwItemAt(i), sku = it && skuOf(it);
      stal[i] = sku && sku.msid ? String(sku.msid) : '';
      if (!byl[i] || !stal[i] || byl[i] === stal[i]) continue;
      var c = vwCardInfo(it);                              // имя и снимок — как в строке самой страницы (на языке показа)
      window.parent.postMessage({type: 'predmet', komnata: kom, tip: baseRole(it.role), byl: byl[i],
        tovar: {msid: stal[i], name: c.name, img: c.img || sku.img, price: +sku.price || 0, url: sku.url || '', shop: sku.shop || ''}}, location.origin);
    }
    sostav = {kom: kom, msid: stal};
  }
  function okna() {                                        // выделение и окно выбора замены — оболочке убрать своё с дороги
    var v = typeof VW !== 'undefined' && VW.sel != null && okno();
    if (!!v !== vydelen) { vydelen = !!v; window.parent.postMessage({type: 'vydelen', open: vydelen}, location.origin); }
    var sh = document.getElementById('sheet'), ic = document.getElementById('itemCard');
    var p = !!((sh && sh.classList.contains('open')) || (ic && ic.offsetWidth));
    if (p !== panel) { panel = p; window.parent.postMessage({type: 'panel', open: p}, location.origin); }
  }

  // Название и картинка в панели выделенного предмета — в магазин, новой вкладкой (владелец TG 3298).
  // На EN — тоже в российский магазин, кнопка «To the shop» (владелец 14.12, TG 3472).
  document.documentElement.classList.add('pokaz-magazin');
  // Явная кнопка «В магазин» в карточке предмета (TG 3435): карточка у страницы одна и переиспользуется — кнопку дописываем один раз
  setInterval(function () {
    var c = document.querySelector('.vcard');
    if (!c) return;
    var b = c.querySelector('.pokaz-vmag');
    if (!b) { b = document.createElement('button'); b.type = 'button'; b.className = 'pokaz-vmag'; c.appendChild(b); c.parentNode._w = 0; }
    var nadpis = en() ? 'To the shop ↗' : 'В магазин ↗';
    if (b.textContent !== nadpis) b.textContent = nadpis;
    var it = typeof vwItemAt === 'function' && typeof VW !== 'undefined' && VW.sel != null ? vwItemAt(VW.sel) : null;
    var net = !/^(\/go\/|https:\/\/)/.test((it && (skuOf(it) || {}).url) || '');
    if (b.hidden !== net) { b.hidden = net; c.parentNode._w = 0; }   // высота карточки изменилась — страница меряет заново
  }, 200);
  // Сверху кадра лежат вкладки оболочки — странице они не видны: место под ними объявляем занятым, карточка туда не встаёт
  if (typeof vwRotPlace === 'function') {
    var mesto = vwRotPlace;
    vwRotPlace = function (box, fr, pad, kept) {
      var a = [].slice.call(arguments), s = kept.concat({left: fr.left, right: fr.right, top: fr.top, bottom: fr.top + 58}), n = s.length;
      a[3] = s;
      var r = mesto.apply(this, a);
      kept.push.apply(kept, s.slice(n));
      return r;
    };
  }
  document.addEventListener('click', function (e) {
    if (!e.target.closest || !e.target.closest('.vcard .vcnm, .vcard .vcth, .vcard .pokaz-vmag')) return;
    var it = typeof vwItemAt === 'function' && typeof VW !== 'undefined' ? vwItemAt(VW.sel) : null, url = it && (skuOf(it) || {}).url;
    if (!/^(\/go\/|https:\/\/)/.test(url || '')) return;
    e.preventDefault(); e.stopPropagation();
    window.open(url, '_blank', 'noopener');
  }, true);

  // Комната без мебели на чертеже: страница пишет «не разобрана», хотя план прочитан и мебель на нём нарисована — не построена комната в 3D. Так и говорим.
  var ishod = window.outcomeTxt;
  if (typeof ishod === 'function') window.outcomeTxt = function () {
    var t = ishod.apply(this, arguments);
    if (typeof unreadShort === 'function' && t === unreadShort()) return en() ? 'not in 3D' : 'в 3D без мебели';
    if (typeof unreadTxt === 'function' && t === unreadTxt()) return en() ? 'We couldn’t build this room in 3D, so it has no furniture' : 'Не получилось построить эту комнату в 3D — мебель в неё не поставили';
    return t;
  };
  // Цена в карточке выделенного предмета: страница берёт её из ценника предмета, а на телефоне ценников нет — берём из самого товара.
  var karta = window.vwRotPlace;
  if (typeof karta === 'function') window.vwRotPlace = function (box, fr, pad0, kept, all, hit, underHint, pr) {
    var it = !pr && typeof vwItemAt === 'function' && typeof VW !== 'undefined' ? vwItemAt(VW.sel) : null;
    return karta.call(this, box, fr, pad0, kept, all, hit, underHint, pr || (it && +(skuOf(it) || {}).price) || 0);
  };

  // Ссылка покупателя (без ключа): чертёж только смотреть — площадь и название комнаты не правятся (владелец TG 3410).
  // Агенту с ключом всё как было. Нажатие на саму комнату по-прежнему открывает её интерьер.
  if (pokupatel) {
    var liniya = window.areaLine;
    if (typeof liniya === 'function') window.areaLine = function () {
      var l = liniya.apply(this, arguments);
      l.t = l.t.replace(' ✎', '');
      ['data-area', 'role', 'tabindex', 'style'].forEach(function (k) { delete l.a[k]; });
      l.a['text-decoration'] = 'none';
      return l;
    };
    window.areaBind = window.areaEdit = function () {};
  }

  // Боевой тур /try (?dannye=1): состав квартиры оболочке — из самой страницы тура, тем же кодом цен и названий, что в её списке.
  var sdannymi = !!boi, poslano = '', pomnim = {}, podbor = null, opros = false, ushli = false;
  // Цвета товара для кружков колонки — то же правило, что у кружков самой страницы тура (`colourFam`: товары ленты роли той же семьи, только с фото,
  // цвет с тем же видом в 3D не нужен), но по ленте ЭТОЙ комнаты. Нет семьи — нет кружков (как в показе: `cveta` в pokaz.json).
  function cvetaIz(s, feed) {
    if (!s || !s.name || !feed || typeof famKey !== 'function' || typeof look3d !== 'function') return null;
    var me = feed.find(function (p) { return p.name === s.name; }), m = famKey(me && me.fam ? me : s), lk = look3d(s), seen = {}, fam = [];
    seen[s.name] = true;
    feed.forEach(function (p) {
      if (!p.img || famKey(p) !== m || (p.name !== s.name && look3d(p) === lk) || (p.name !== s.name && seen[p.name])) return;
      seen[p.name] = true; fam.push(p);
    });
    if (!me) fam.unshift(s);
    if (!fam.length || (fam.length === 1 && !fam[0].swatch)) return null;   // один цвет — один кружок (как у показа), но только с цветом по фото
    return fam.map(function (p, k) {
      return {hex: p.swatch || null, name: typeof colourName === 'function' ? colourName(fam, k) : String(p.name || ''), msid: String(p.msid || p.name),
        img: p.img ? new URL(p.img, document.baseURI).href : '', price: p.price ? toCard(p.price) : 0, url: p.url || ''};
    });
  }
  function tipRu(r) { return typeof trTipRu === 'function' ? trTipRu(r) : r; }   // английский вид ответа нейросети → русский (словарь страницы)
  function predmetyIz(v, zhivye) {
    var spisokTov = zhivye ? items.concat(typeof variantDecor === 'function' ? variantDecor(v) : []) : (v.items || []).concat(v.decor || []);
    var po = {}, res = [], mask = typeof MASK === 'function' && MASK();
    spisokTov.forEach(function (it) {
      var s = it && (zhivye ? skuOf(it) : it.sku);
      if (!s || !s.name) return;
      var klyuch = s.msid ? String(s.msid) : String(s.name);
      if (po[klyuch]) { po[klyuch].sht++; return; }
      var rol = baseRole(it.role), feed = typeof byRoomOf === 'function' ? byRoomOf(v, D.feeds, rol) : (D.feeds || {})[rol];
      res.push(po[klyuch] = {msid: klyuch, tip: tipRu(rol), tip_en: (window.__trText && window.__trText(tipRu(rol))) || 'item', nota: typeof trKorobkaNota === 'function' ? trKorobkaNota(it) : '', name: String(itemName(s, it.role) || rol), shop: mask ? '' : s.shop || '', price: s.price ? toCard(s.price) : 0,
        img: s.img ? new URL(s.img, document.baseURI).href : '', url: s.url || '', sht: 1, podbor: !!(feed && feed.length > 1), cveta: cvetaIz(s, feed)});
    });
    return res;
  }
  // Z87 (25.12, живая проба): готовые кадры комнаты — и автозаказ после расстановки (страница нашла их в кэше рендера: `check`, `cached`), и снятые кнопкой — во вкладку «Фото» оболочки.
  // Раньше оболочка брала во «Фото» только кадры своей кнопки, и готовые кадры гостиной тура не показывала («Фото этой комнаты ещё нет»), а значит и «Обновить» не появлялась.
  // Берём последнюю съёмку варианта комнаты (оба кадра одной пачки); устаревшую (комнату правили) тоже — «Фотографии устарели» и «Обновить» нужны именно ей.
  function fotoKomnat(vs, komnaty) {
    var res = [], vse = typeof shots !== 'undefined' && Array.isArray(shots) ? shots : [];
    if (!vse.length || typeof isPhotoShot !== 'function') return res;
    komnaty.forEach(function (k) {
      var i = variantOf(k.id), v = i >= 0 ? vs[i] : null;
      if (!v) return;
      var l = vse.filter(function (x) { return x && x.vid === v.id && x.url && !x.svc && !x.orphan && isPhotoShot(x); });
      if (!l.length) return;
      var t = Math.max.apply(null, l.map(function (x) { return +x.ts || 0; }));
      var kadry = l.filter(function (x) { return (+x.ts || 0) === t; }).sort(function (a, b) { return String(a.camera || 'C1') < String(b.camera || 'C1') ? -1 : 1; }), vid = {};
      kadry.forEach(function (x) { var u = new URL(x.url, document.baseURI).href; if (!vid[u]) { vid[u] = 1; res.push({komnata: k.id, src: u}); } });
    });
    return res;
  }
  function dannye() {
    var vs = allVariants(), komnaty = (D.apartment_rooms || []).map(function (r) {
      var i = variantOf(r.id);
      if (i >= 0 && i === cur && items.length) pomnim[r.id] = predmetyIz(vs[i], true);
      // Z30 Ф7: мебель этой комнаты ещё ставится (страница тура сама пишет «подбирается») — оболочка вместо «предметов нет» пишет «Мебель ставим…»
      var stavim = (i >= 0 && typeof varPending === 'function' && !!varPending(vs[i])) || (typeof roomOutcome === 'function' && roomOutcome(r.id) === 'pending');
      // Z94: нет подходящего товара — оболочка вместо «предметов нет» пишет причину тем же текстом, что страница тура
      var pochemu = typeof roomOutcome === 'function' && roomOutcome(r.id) === 'no_space' ? outcomeTxt(r.id, false) : '';
      return {id: r.id, kind: r.kind, title_ru: r.titleRu || r.titleEn || r.id, title_en: r.titleEn || r.titleRu || r.id, area_m2: +r.areaM2 || 0,
        predmety: pomnim[r.id] || (i >= 0 ? predmetyIz(vs[i], false) : []), mebel_zhdem: stavim, pochemu: pochemu,
        foto_mozhno: typeof trPhotoOk === 'function' && trPhotoOk(r.id)};   // то же правило, что у страницы 3D (`photo_ok`): размерам не верим — кнопки «Сделать фото» нет
    });
    if (!komnaty.length) komnaty = vs.map(function (v) { var id = roomIdOf(v); return {id: id, title_ru: v.title || id, title_en: v.title || id, area_m2: 0, predmety: predmetyIz(v, false)}; });
    return {komnaty: komnaty, foto_zhdem: typeof FZ === 'object' && FZ.n > 0, foto_status: typeof FOTO_ST === 'object' && FOTO_ST ? FOTO_ST : null, bez_magazinov_en: !!(typeof MASK === 'function' && MASK()), vidy: {foto: fotoKomnat(vs, komnaty)}, rieltor: null, kvartira: {
      komnat: komnaty.filter(function (k) { return k.kind === 'living' || k.kind === 'bedroom'; }).length,
      area_m2: komnaty.reduce(function (a, k) { return a + k.area_m2; }, 0)}};
  }
  function poslat() {
    if (!sdannymi || ushli) return;   // ушли в мастер — оболочке данных больше не шлём (её заглушка «Загружаем планировку…» остаётся до перехода)
    // Агент с ключом ДО «Подтвердить планировку» («Посмотреть планировку» у задания с мебелью «после подтверждения») — на страницу мастера: там шаг проверки
    // («Ваша планировка», лист слева, «Подтвердить»), правка руками «✎ Отредактировать планировку». Слово владельца TG 6039/6041 (16.12, поздней TG 5949/5951):
    // «в мастере у агента до „Подтвердить планировку“, НЕ в дизайне покупателя». После подтверждения и покупателю — оболочка. Раз за открытие, сразу к плану (`plan: true`).
    // Z124: подтверждённого агента (`trpOk`: сервер или метка браузера) на проверку не возвращаем — иначе «Смотреть в 3D →» после «Всё верно» гнала по кругу, пока у комнаты «после подтверждения» нет мебели.
    // Пока правки с сервера не пришли (`trAwaitCheckWait`), решение откладываем: без данных оболочке не шлём
    if (!ushli && q.get('k') && typeof trAwaitCheckWait === 'function' && trAwaitCheckWait()) return;
    if (!ushli && q.get('k') && typeof trAwaitCheck === 'function' && trAwaitCheck()) { ushli = true; window.parent.postMessage({type: 'staryj', plan: true}, location.origin); return; }
    // Z45 (владелец TG 6410): сначала «уходим в мастер», потом данные — иначе оболочка успевала нарисовать себя между двумя сообщениями (мелькание перед проверкой планировки)
    var d = dannye(), s = JSON.stringify(d);
    if (s !== poslano) { poslano = s; window.parent.postMessage({type: 'dannye', d: d}, location.origin); }
    var qz = document.querySelector('#qzBox.on, #mixBox.on');
    if (!!qz !== opros) { opros = !!qz; window.parent.postMessage({type: 'opros', open: opros}, location.origin); }
  }
  var podborOtkryt = false;
  function podborSledim() {                               // окно подбора открылось/закрылось — оболочка ставит его поверх своей правой панели (TG 5703)
    var s = document.getElementById('sheet');
    if (!s || s.rsSled) return;
    s.rsSled = true;
    new MutationObserver(function () {
      var o = s.classList.contains('open');
      if (o !== podborOtkryt) { podborOtkryt = o; window.parent.postMessage({type: 'podbor-okno', open: o}, location.origin); }
    }).observe(s, {attributes: true, attributeFilter: ['class']});
  }
  function podobrat() {                                   // «Заменить» из колонки — окно подбора самой страницы тура
    if (!podbor) return;
    var i = variantOf(podbor.komnata);
    if (i < 0 || podbor.popytki++ > 10) { podbor = null; return; }
    if (i !== cur || !okno()) { vwOpenVariant(i); return; }
    var it = items.find(function (x) { var s = skuOf(x); return s && String(s.msid || s.name) === String(podbor.msid); });
    var r = it && vwRowOf(it), b = r && r.querySelector('[data-rep]');
    if (b) { podbor = null; b.click(); }
  }

  // Z87: отказ заказа фото (текст страницы 3D, `VJ.err`) — оболочке: её рамка на «Интерьере» скрывает окно фото, человек отказа не видел. Пусто — отказ снят (новый заказ).
  var bedaPosl = '';
  function fotoBedaSled() {
    if (typeof VJ !== 'object' || !VJ) return;
    var t = VJ.err ? String(VJ.err) : '', v = allVariants()[cur], k = v ? roomIdOf(v) : '', s = t ? k + '|' + t : '';
    if (s === bedaPosl) return;
    bedaPosl = s;
    window.parent.postMessage({type: 'foto-beda', komnata: k, text: t}, location.origin);
  }
  var skazano = false;
  setInterval(function () {
    gruz();
    if (!ready()) return;
    if (window.__preOnly && !preStart) { preStart = true; if (typeof mcSoon === 'function') mcSoon(); }   // сцены не будет — очередь моделей запускаем сами
    poslat();
    fotoBedaSled();
    if (!skazano) { skazano = true; window.parent.postMessage({type: 'gotovo'}, location.origin); }
    if (!spisok) {
      var gg = gruppy();
      if (gg.length) { spisok = true; window.parent.postMessage({type: 'otdelka-spisok', gruppy: gg}, location.origin); }
    }
    if (!sdannymi) sverit();
    podborSledim(); okna(); if (!window.__preOnly) podobrat();   // подбор открывает окно комнаты — пока «Фото», ждёт
    if (!sdannymi) snimatMozhno();                         // боевой тур снимает своим путём — ему это не нужно
    otdelka.splice(0).forEach(function (d) { devSet(d.gid, d.vid); if (d.fokus) vzglyadNaPol(d.gid); });
    if (zamena.length && !window.__preOnly) {   // замена открывает окно комнаты — пока «Фото», лежит в очереди
      spiski = {};                                          // товар заменили — список моделей считаем заново
      zamena.splice(0).forEach(function (d) {
        window.parent.postMessage({type: 'zameneno', msid: d.msid, ok: zamenit(d)}, location.origin);
      });
      shown = ''; show();                                  // вернуть тот вид, что был до замены
      return;
    }
    show();
    // боевой тур: «Сделать фото» — той же функцией, что кнопка страницы, когда окно этой комнаты уже открыто
    if (foto && foto === want.komnata && want.vid === 'interyer' && okno() && typeof vwRealistic === 'function') {
      foto = '';
      if (TRIAL() && !trPhotoHere()) vwMode('photo');      // размеры не подтверждены — страница не снимает и сама пишет, что фото ещё нет
      else vwRealistic();
      return;
    }
    var s = window.__vidyKvartiry.state();                 // человек прошёл в другую комнату — правая колонка идёт за ним
    if (s.open && s.style === 'walk' && s.here && s.here !== here) {
      here = s.here; want.komnata = s.here; shown = want.vid + '|' + s.here;
      if (typeof mcPrio === 'function') mcPrio(s.here);
      window.parent.postMessage({type: 'komnata', id: s.here}, location.origin);
    }
  }, 400);
})();
