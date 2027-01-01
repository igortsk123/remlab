/* Маяк использования (Z177, зона З; kontrakt-z.md § 3.1). Один файл без зависимостей: подключается на странице тура покупателя и страницы агента.
 * Покупатель: RemlabUsage.init({ job: "<id задания>" }) — сам шлёт «открыл», пульс раз в 60 с (пока вкладка видна) и переходы в магазин.
 *   Метки в разметке: <a data-item="<id товара>" href="https://магазин/..."> — нажатие уходит как shop.click (в событие идёт только домен).
 *   Вручную: RemlabUsage.room(key), .photo(key, n), .view3d(), .product(itemId[, roomKey]), .replace(itemId, fromId[, auto]).
 * Агент (ключ правки в адресе ?k=): RemlabUsage.init({ job, k, agent: true }) — вручную .copied() («ссылка скопирована»), .editor().
 * Без IP, без имён, без cookie: sid — случайный, живёт в sessionStorage вкладки. Режим просмотра агентом/владельцем: init({ preview: true }) — ничего не шлёт. */
(function (w) {
  "use strict";
  var cfg = null, sid = "", active = 0, since = 0;

  function rnd() {
    var a = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", s = "", i, b;
    try { b = new Uint8Array(16); w.crypto.getRandomValues(b); for (i = 0; i < 16; i++) s += a.charAt(b[i] % 62); } catch { for (i = 0; i < 16; i++) s += a.charAt(Math.floor(Math.random() * 62)); }
    return s;
  }
  function getSid() {
    try { var s = w.sessionStorage.getItem("rlu_sid"); if (s && /^[A-Za-z0-9_-]{8,24}$/.test(s)) return s; s = rnd(); w.sessionStorage.setItem("rlu_sid", s); return s; } catch { return rnd(); }
  }
  function post(url, obj) {
    var body = JSON.stringify(obj);
    var net = cfg && cfg.net;   // страница тура (песочница `lib/trial/tour-page.ts`) подменяет window.fetch/sendBeacon и режет /api/**: ей передают НАСТОЯЩИЕ функции, взятые до подмены
    try { var sb = net ? net.beacon : (w.navigator && w.navigator.sendBeacon ? w.navigator.sendBeacon.bind(w.navigator) : null); if (sb && sb(url, new Blob([body], { type: "text/plain" }))) return; } catch { /* ниже */ }
    try { (net ? net.fetch : w.fetch.bind(w))(url, { method: "POST", body: body, keepalive: true, headers: { "content-type": "text/plain" } }).catch(function () {}); } catch { /* статистика не ломает страницу */ }
  }
  function send(ev, extra) {
    if (!cfg || cfg.preview || cfg.agent) return;   // просмотр и страница агента/владельца в покупательские события не пишут
    var o = { job: cfg.job, sid: sid, ev: ev }, k;
    for (k in extra) if (extra[k] !== undefined && extra[k] !== null) o[k] = extra[k];
    post(cfg.buyerUrl, o);
  }
  function now() { return Date.now(); }
  function seconds() { return Math.floor((active + (since ? now() - since : 0)) / 1000); }
  // Накопленные секунды живут и в sessionStorage рядом с `rlu_sid`: тур сам перезагружается при новой версии задания, а сервер принимает пульс только если секунд больше записанного —
  // без этого время «второго захода» терялось бы (замечание a15 к s1, п. 1)
  function saveAct() { try { w.sessionStorage.setItem("rlu_act", String(seconds())); } catch { /* нет хранилища — считаем в памяти */ } }
  function loadAct() { try { var n = parseInt(w.sessionStorage.getItem("rlu_act") || "", 10); return n > 0 && n < 86400 ? n * 1000 : 0; } catch { return 0; } }
  function pulseNow() { send("pulse", { activeSec: seconds() }); saveAct(); }
  function visible() { return !w.document.visibilityState || w.document.visibilityState === "visible"; }
  function host(href) { try { return new URL(href, w.location.href).hostname.toLowerCase(); } catch { return ""; } }

  var api = {
    init: function (o) {
      if (cfg || !o || !/^[A-Za-z0-9_-]{22}$/.test(o.job || "")) return;
      cfg = { job: o.job, k: o.k || "", agent: !!o.agent, preview: !!o.preview, buyerUrl: o.buyerUrl || "/api/usage/buyer", agentUrl: o.agentUrl || "/api/usage/agent", net: o.net || null };
      if (cfg.preview || cfg.agent) return;
      sid = getSid();
      active = loadAct();
      send("open", { lang: ((w.document.documentElement.lang || "") + "").slice(0, 5) || undefined });
      since = visible() ? now() : 0;
      w.document.addEventListener("visibilitychange", function () {
        if (visible()) { since = now(); } else if (since) { active += now() - since; since = 0; pulseNow(); }
      });
      w.setInterval(function () { if (since) pulseNow(); }, 60000);
      w.addEventListener("pagehide", function () { if (since) { active += now() - since; since = now(); } pulseNow(); });
      w.document.addEventListener("click", function (e) {
        var el = e.target && e.target.closest ? e.target.closest("a[data-item]") : null;
        if (el) send("shop", { item: el.getAttribute("data-item"), host: host(el.getAttribute("href") || "") });
      }, true);
    },
    room: function (key) { send("room", { room: key }); },
    photo: function (key, n) { send("photo", { room: key, n: n }); },
    view3d: function () { send("view3d"); },
    product: function (item, room) { send("product", { item: item, room: room }); },
    replace: function (item, from, auto) { send("replace", { item: item, from: from, auto: auto ? true : undefined }); },   // auto — замена системой, сервер её не считает
    copied: function () { if (cfg && cfg.agent && !cfg.preview) post(cfg.agentUrl, { job: cfg.job, k: cfg.k, ev: "copied" }); },
    editor: function () { if (cfg && cfg.agent && !cfg.preview) post(cfg.agentUrl, { job: cfg.job, k: cfg.k, ev: "editor" }); }
  };
  w.RemlabUsage = api;
})(typeof window !== "undefined" ? window : this);
