// Страница сотни внутри оболочки показа (?embed=1): нужный вид и комната по сообщениям оболочки, свои панели спрятаны.
// Без ?embed=1 или вне iframe не делает ничего — страница ведёт себя как раньше.
(function () {
  var q = new URLSearchParams(location.search);
  if (q.get('embed') !== '1' || window.parent === window) return;
  document.documentElement.classList.add('pokaz-vid');
  if (q.get('chist') === '1') document.documentElement.classList.add('pokaz-chist');
  var want = {vid: q.get('vid') || 'interyer', komnata: q.get('komnata') || ''}, shown = '', here = '';

  function ready() {
    var k = window.__vidyKvartiry;
    return !!(k && k.has() && typeof allVariants === 'function' && allVariants().length);
  }
  function variantOf(id) { return allVariants().findIndex(function (v) { return roomIdOf(v) === id; }); }

  function okno() { var s = document.getElementById('shot'); return !!s && s.classList.contains('on'); }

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
    var en = q.get('lang') === 'en';
    return devGroups().filter(function (g) { return g.kind === 'flooring' || g.kind === 'walls'; }).map(function (g) {
      return {id: g.id, kind: g.kind, vybrano: (devPick(g) || {}).id, variants: g.variants.map(function (v) {
        var m = v.material || {};
        return {id: v.id, name: (en && v.name_en) || v.name, hex: m.colorHex || null, img: m.previewUrl ? new URL(m.previewUrl, document.baseURI).href : null};
      })};
    });
  }

  addEventListener('message', function (e) {
    var d = e.data;
    if (e.origin !== location.origin || e.source !== window.parent || !d) return;
    if (d.type === 'zamena') zamena.push(d);
    else if (d.type === 'otdelka') otdelka.push(d);
    else if (d.type === 'foto') foto = String(d.komnata || '');
    else if (d.type === 'vid') {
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
    if (v !== vydelen) { vydelen = v; if (v) window.parent.postMessage({type: 'vydelen'}, location.origin); }
    var sh = document.getElementById('sheet'), ic = document.getElementById('itemCard');
    var p = !!((sh && sh.classList.contains('open')) || (ic && ic.offsetWidth));
    if (p !== panel) { panel = p; window.parent.postMessage({type: 'panel', open: p}, location.origin); }
  }

  // Название и картинка в панели выделенного предмета — в магазин, новой вкладкой (владелец TG 3298). На EN ссылок магазинов нет, как в /demo.
  if (q.get('lang') !== 'en') {
    document.documentElement.classList.add('pokaz-magazin');
    document.addEventListener('click', function (e) {
      if (!e.target.closest || !e.target.closest('.vcard .vcnm, .vcard .vcth')) return;
      var it = typeof vwItemAt === 'function' && typeof VW !== 'undefined' ? vwItemAt(VW.sel) : null, url = it && (skuOf(it) || {}).url;
      if (!/^(\/go\/|https:\/\/)/.test(url || '')) return;
      e.preventDefault(); e.stopPropagation();
      window.open(url, '_blank', 'noopener');
    }, true);
  }

  var skazano = false;
  setInterval(function () {
    if (!ready()) return;
    if (!skazano) { skazano = true; window.parent.postMessage({type: 'gotovo'}, location.origin); }
    if (!spisok) {
      var gg = gruppy();
      if (gg.length) { spisok = true; window.parent.postMessage({type: 'otdelka-spisok', gruppy: gg}, location.origin); }
    }
    sverit(); okna();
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
    if (s.open && s.style === 'walk' && s.here && s.here !== here) {
      here = s.here; want.komnata = s.here; shown = want.vid + '|' + s.here;
      window.parent.postMessage({type: 'komnata', id: s.here}, location.origin);
    }
  }, 400);
})();
