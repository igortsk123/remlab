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

  addEventListener('message', function (e) {
    var d = e.data;
    if (e.origin !== location.origin || e.source !== window.parent || !d || d.type !== 'vid') return;
    want = {vid: String(d.vid || 'interyer'), komnata: String(d.komnata || '')};
    show();
  });

  var skazano = false;
  setInterval(function () {
    if (!ready()) return;
    if (!skazano) { skazano = true; window.parent.postMessage({type: 'gotovo'}, location.origin); }
    show();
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
