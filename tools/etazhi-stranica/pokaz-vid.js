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
      if (p && p.id === 'vkStage' && r.pokazTop !== top) { r.pokazTop = top; r.setClearColor(0x000000, top ? 0 : 1); }
    });
    requestAnimationFrame(fon);
  }
  requestAnimationFrame(fon);

  function ready() {
    var k = window.__vidyKvartiry;
    return !!(k && k.has() && typeof allVariants === 'function' && allVariants().length);
  }
  function variantOf(id) { return allVariants().findIndex(function (v) { return roomIdOf(v) === id; }); }

  function okno() { var s = document.getElementById('shot'); return !!s && s.classList.contains('on'); }

  var sverhu = true;                                       // вкладка «3D вид» открывается видом сверху; дальше — куда зашёл человек
  function show() {
    var key = want.vid + '|' + want.komnata;
    if (key === shown || !ready()) return;
    shown = key;
    here = want.komnata;                                   // свою же смену комнаты оболочке не докладываем
    var k = window.__vidyKvartiry, i = variantOf(want.komnata);
    if (want.vid === 'plan') {                              // планировка — сама страница: чертёж с мебелью на языке показа
      if (k.state().open) k.close();
      if (okno()) document.getElementById('shotx').click();
      return;
    }
    if (want.vid === 'tur' && sverhu) return void k.open('axon');   // кукольный домик: крутить и смотреть (TG 3356)
    if (want.vid === 'tur' || i < 0) return void k.open('walk', want.komnata || undefined);   // без товаров окна комнаты нет — идём прогулкой
    if (k.state().open) k.close();
    vwOpenVariant(i);
    vwMode('walk');
  }

  // замена товара и отделка — функциями самой страницы, теми же, что у её кнопки «Заменить» и раздела отделки
  var zamena = [], otdelka = [], spisok = false, foto = '';
  function zamenit(d) {
    var i = variantOf(d.komnata);
    if (i < 0) return false;
    vwOpenVariant(i);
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
    else if (d.type === 'foto') foto = String(d.komnata || '');
    else if (d.type === 'podbor') podbor = {komnata: String(d.komnata || ''), msid: String(d.msid || ''), popytki: 0};
    else if (d.type === 'vid') {
      if (d.snova || String(d.vid) !== want.vid) sverhu = true;
      else if (String(d.komnata || '') !== want.komnata) sverhu = false;   // комнату выбрали в списке — заходим в неё
      want = {vid: String(d.vid || 'interyer'), komnata: String(d.komnata || '')};
      if (d.snova) shown = '';                            // нажали вкладку — вернуть этот вид, даже если поверх него фото
      show();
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

  // Название и картинка в панели выделенного предмета — в магазин, новой вкладкой (владелец TG 3298). На EN ссылок магазинов нет, как в /demo.
  if (!en()) {
    document.documentElement.classList.add('pokaz-magazin');
    document.addEventListener('click', function (e) {
      if (!e.target.closest || !e.target.closest('.vcard .vcnm, .vcard .vcth')) return;
      var it = typeof vwItemAt === 'function' && typeof VW !== 'undefined' ? vwItemAt(VW.sel) : null, url = it && (skuOf(it) || {}).url;
      if (!/^(\/go\/|https:\/\/)/.test(url || '')) return;
      e.preventDefault(); e.stopPropagation();
      window.open(url, '_blank', 'noopener');
    }, true);
  }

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
  if (!/[?&]k=[A-Za-z0-9_-]{22}/.test(location.search)) {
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
  function predmetyIz(v, zhivye) {
    var spisokTov = zhivye ? items.concat(typeof variantDecor === 'function' ? variantDecor(v) : []) : (v.items || []).concat(v.decor || []);
    var po = {}, res = [], mask = typeof MASK === 'function' && MASK();
    spisokTov.forEach(function (it) {
      var s = it && (zhivye ? skuOf(it) : it.sku);
      if (!s || !s.name) return;
      var klyuch = s.msid ? String(s.msid) : String(s.name);
      if (po[klyuch]) { po[klyuch].sht++; return; }
      var rol = baseRole(it.role), feed = typeof byRoomOf === 'function' ? byRoomOf(v, D.feeds, rol) : (D.feeds || {})[rol];
      res.push(po[klyuch] = {msid: klyuch, tip: rol, tip_en: (window.__trText && window.__trText(rol)) || 'item', name: String(itemName(s, it.role) || rol), shop: mask ? '' : s.shop || '', price: s.price ? toCard(s.price) : 0,
        img: s.img ? new URL(s.img, document.baseURI).href : '', url: mask ? '' : s.url || '', sht: 1, podbor: !!(feed && feed.length > 1)});
    });
    return res;
  }
  function dannye() {
    var vs = allVariants(), komnaty = (D.apartment_rooms || []).map(function (r) {
      var i = variantOf(r.id);
      if (i >= 0 && i === cur && items.length) pomnim[r.id] = predmetyIz(vs[i], true);
      return {id: r.id, kind: r.kind, title_ru: r.titleRu || r.titleEn || r.id, title_en: r.titleEn || r.titleRu || r.id, area_m2: +r.areaM2 || 0,
        predmety: pomnim[r.id] || (i >= 0 ? predmetyIz(vs[i], false) : [])};
    });
    if (!komnaty.length) komnaty = vs.map(function (v) { var id = roomIdOf(v); return {id: id, title_ru: v.title || id, title_en: v.title || id, area_m2: 0, predmety: predmetyIz(v, false)}; });
    return {komnaty: komnaty, bez_magazinov_en: !!(typeof MASK === 'function' && MASK()), vidy: {foto: []}, rieltor: null, kvartira: {
      komnat: komnaty.filter(function (k) { return k.kind === 'living' || k.kind === 'bedroom'; }).length,
      area_m2: komnaty.reduce(function (a, k) { return a + k.area_m2; }, 0)}};
  }
  function poslat() {
    if (!sdannymi) return;
    var d = dannye(), s = JSON.stringify(d);
    if (s !== poslano) { poslano = s; window.parent.postMessage({type: 'dannye', d: d}, location.origin); }
    var qz = document.querySelector('#qzBox.on, #mixBox.on');
    if (!!qz !== opros) { opros = !!qz; window.parent.postMessage({type: 'opros', open: opros}, location.origin); }
    // агенту до «Подтвердить планировку» новая оболочка не помощник: подтверждение и правки — в прежнем туре
    if (!ushli && q.get('k') && typeof trAwaitConfirm === 'function' && trAwaitConfirm()) { ushli = true; window.parent.postMessage({type: 'staryj'}, location.origin); }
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

  var skazano = false;
  setInterval(function () {
    if (!ready()) return;
    poslat();
    if (!skazano) { skazano = true; window.parent.postMessage({type: 'gotovo'}, location.origin); }
    if (!spisok) {
      var gg = gruppy();
      if (gg.length) { spisok = true; window.parent.postMessage({type: 'otdelka-spisok', gruppy: gg}, location.origin); }
    }
    if (!sdannymi) sverit();
    okna(); podobrat();
    otdelka.splice(0).forEach(function (d) { devSet(d.gid, d.vid); });
    if (zamena.length) {
      zamena.splice(0).forEach(function (d) {
        window.parent.postMessage({type: 'zameneno', msid: d.msid, ok: zamenit(d)}, location.origin);
      });
      shown = ''; show();                                  // вернуть тот вид, что был до замены
      return;
    }
    show();
    // «Сделать фото» — той же функцией, что кнопка страницы, когда окно этой комнаты уже открыто
    if (foto && foto === want.komnata && want.vid === 'interyer' && okno() && typeof vwRealistic === 'function') {
      foto = '';
      if (TRIAL() && !trPhotoHere()) vwMode('photo');      // размеры не подтверждены — страница не снимает и сама пишет, что фото ещё нет
      else vwRealistic();
      return;
    }
    if (want.vid === 'plan' && okno()) {                    // нажали комнату на чертеже — это уже «Интерьер» той комнаты
      var v = allVariants()[cur], id = v ? roomIdOf(v) : want.komnata;
      want = {vid: 'interyer', komnata: id}; here = id; shown = 'interyer|' + id;
      window.parent.postMessage({type: 'komnata', id: id, vid: 'interyer'}, location.origin);
      return;
    }
    var s = window.__vidyKvartiry.state();                 // человек прошёл в другую комнату — правая колонка идёт за ним
    if (s.open && s.style === 'walk' && want.vid === 'tur') sverhu = false;
    if (s.open && s.style === 'walk' && s.here && s.here !== here) {
      here = s.here; want.komnata = s.here; shown = want.vid + '|' + s.here;
      window.parent.postMessage({type: 'komnata', id: s.here}, location.origin);
    }
  }, 400);
})();
