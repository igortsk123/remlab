'use strict';
// Фото как на /demo (владелец TG 3346): палец двигает снимок по ширине, у края свайп — другой снимок; тап — во весь экран, там
// щипок ×1–4, двойной тап ×2,5, перетаскивание увеличенного, вбок — соседний снимок, вниз — закрыть. Перенесено из `flat215-demo`
// (`vwIsSwipe`, `vwPanMove`, `vwPanEnd`, `vwSwipeWire`, `vwTapZoom`, `vwZoom`). Файл самодостаточный: стили внутри.
const Foto = (() => {
  const CSS = `
#vzoom{position:fixed;inset:0;z-index:20;background:#111;display:none;touch-action:none;overflow:hidden;-webkit-user-select:none;user-select:none}
#vzoom.on{display:block}#vzoom img{position:absolute;left:50%;top:50%;max-width:100%;max-height:100%;transform-origin:center;-webkit-user-drag:none;transform:translate(-50%,-50%)}
#vzoom img.vzg{will-change:transform}
#vzoom .vzx{position:absolute;top:calc(12px + env(safe-area-inset-top,0px));right:12px;width:42px;height:42px;border-radius:50%;border:0;background:rgba(255,255,255,.9);color:#222;font-size:22px;z-index:2;transition:opacity .2s;cursor:pointer}
#vzoom .vzcams{position:absolute;left:0;right:0;margin:0 auto;width:max-content;max-width:calc(100% - 32px);box-sizing:border-box;bottom:calc(16px + env(safe-area-inset-bottom,0px));display:flex;gap:2px;padding:3px;border-radius:999px;z-index:2;background:rgba(24,20,17,.55);backdrop-filter:blur(8px);transition:opacity .2s}
#vzoom .vzcams[hidden]{display:none}
#vzoom .vzcams button{border:0;background:transparent;color:#fff;font:600 13px/1.1 system-ui,sans-serif;padding:8px 12px;border-radius:999px;cursor:pointer;white-space:nowrap;opacity:.85}
#vzoom .vzcams button.on{background:#fff;color:#2b2622;opacity:1}
#vzoom .vzarr{position:absolute;top:50%;transform:translateY(-50%);width:44px;height:44px;border-radius:50%;border:0;background:rgba(255,255,255,.9);color:#222;font-size:26px;line-height:1;cursor:pointer;z-index:2;transition:opacity .2s}
#vzoom .vzarr.l{left:14px}#vzoom .vzarr.r{right:14px}
#vzoom.nox .vzx,#vzoom.nox .vzcams,#vzoom.nox .vzarr{opacity:0;pointer-events:none}
@media(hover:none){#vzoom .vzarr{display:none}}
#vzoom .vzh{position:absolute;left:50%;bottom:calc(68px + env(safe-area-inset-bottom,0px));transform:translateX(-50%);background:rgba(255,255,255,.92);color:#222;border-radius:999px;padding:8px 14px;font:600 13px/1.3 system-ui,sans-serif;width:max-content;max-width:calc(100% - 24px);text-align:center;pointer-events:none}`;

  // свайп: ≥ 50 px, заметно больше вбок, чем по вертикали, и быстро (≤ 700 мс)
  const isSwipe = (dx, dy, ms) => Math.abs(dx) >= 50 && Math.abs(dx) > 1.5 * Math.abs(dy) && ms <= 700;
  // фото двигается за пальцем 1:1: новое `scrollLeft` в пределах снимка и резинка за краем
  const panMove = (sl0, dx, over) => { const o = Math.max(0, over || 0), t = sl0 - dx, sl = Math.max(0, Math.min(o, t)); return {sl, rub: Math.round((sl - t) * 0.3)}; };
  // соседний снимок — только свайп, начатый, когда фото уже стояло у края в сторону жеста (или фото не шире области)
  const panEnd = (dx, dy, ms, sl0, over, many) => {
    if (!many || !isSwipe(dx, dy, ms)) return 0;
    const o = Math.max(0, over || 0);
    if (dx < 0 && sl0 >= o - 2) return 1;
    if (dx > 0 && sl0 <= 2) return -1;
    return 0;
  };

  // снимок на странице: `el` — прокручиваемая рамка с одной картинкой; `many()` — есть ли другие снимки, `go(±1)`, `open()`
  function wire(el, {many, go, open}) {
    let p = null, q0 = null, fling = 0, lastScroll = 0;
    const im = () => el.querySelector('img'), over = () => Math.max(0, el.scrollWidth - el.clientWidth);
    const rub = x => { const i = im(); i.style.transition = x ? 'none' : 'transform .2s ease'; i.style.transform = x ? `translateX(${x}px)` : ''; };
    const glide = v => {                                     // инерция броска
      if (Math.abs(v) < 0.3) return; let t0 = performance.now();
      const step = now => { const dt = Math.min(40, now - t0); t0 = now; const o = over(), sl = el.scrollLeft - v * dt;
        el.scrollLeft = Math.max(0, Math.min(o, sl)); v *= Math.pow(0.95, dt / 16);
        fling = (Math.abs(v) < 0.02 || sl <= 0 || sl >= o) ? 0 : requestAnimationFrame(step); };
      fling = requestAnimationFrame(step);
    };
    el.addEventListener('scroll', () => { lastScroll = performance.now(); }, {passive: true});
    el.addEventListener('pointerdown', e => {
      if (fling) { cancelAnimationFrame(fling); fling = 0; }
      q0 = {x: e.clientX, y: e.clientY, sl: el.scrollLeft, still: performance.now() - lastScroll > 150};
      p = e.pointerType === 'mouse' ? null : {x: e.clientX, y: e.clientY, t: Date.now(), sl: el.scrollLeft, o: over(), ax: '', lx: e.clientX, lt: e.timeStamp, v: 0};
    });
    el.addEventListener('pointermove', e => {
      if (!p) return; const dx = e.clientX - p.x, dy = e.clientY - p.y;
      if (!p.ax) { if (Math.hypot(dx, dy) <= 8) return; p.ax = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'; }
      if (p.ax !== 'x') return;
      const m = panMove(p.sl, dx, p.o); el.scrollLeft = m.sl; rub(m.rub);
      const dt = e.timeStamp - p.lt; if (dt > 0) { p.v = 0.6 * ((e.clientX - p.lx) / dt) + 0.4 * p.v; p.lx = e.clientX; p.lt = e.timeStamp; }
    });
    el.addEventListener('pointercancel', () => { p = q0 = null; rub(0); });
    el.addEventListener('pointerup', e => {
      const q = p, t = q0; p = q0 = null; rub(0);
      // тап — сдвиг пальца < 8 px и фото не прокрутилось
      if (t && t.still && Math.hypot(e.clientX - t.x, e.clientY - t.y) < 8 && Math.abs(el.scrollLeft - t.sl) < 1) return open();
      if (!q || q.ax !== 'x') return;
      const d = panEnd(e.clientX - q.x, e.clientY - q.y, Date.now() - q.t, q.sl, q.o, many());
      if (d) return go(d);
      if (e.timeStamp - q.lt < 80) glide(q.v);
    });
  }

  // во весь экран: `list` — [{url}], `names` — подписи снимков, `onPick(номер)` — какой смотрели последним
  function zoom(url, list, {en, names = [], onPick} = {}) {
    if (!document.getElementById('vzoom-css')) { const s = document.createElement('style'); s.id = 'vzoom-css'; s.textContent = CSS; document.head.append(s); }
    let z = document.getElementById('vzoom');
    if (!z) {
      z = document.createElement('div'); z.id = 'vzoom';
      z.innerHTML = '<img alt="" draggable="false"><button type="button" class="vzx">×</button><button class="vzarr l" type="button">‹</button><button class="vzarr r" type="button">›</button><div class="vzcams" role="tablist"></div>';
      document.body.append(z);
    }
    if (z.classList.contains('on')) return;
    const L = list.filter(x => x && x.url); let at = L.findIndex(x => x.url === url); const many = at >= 0 && L.length > 1, at0 = at;
    const im = z.querySelector('img'), bx = z.querySelector('.vzx'), dots = z.querySelector('.vzcams'), arr = [...z.querySelectorAll('.vzarr')];
    bx.setAttribute('aria-label', en ? 'Close' : 'Закрыть'); arr[0].setAttribute('aria-label', en ? 'Back' : 'Назад'); arr[1].setAttribute('aria-label', en ? 'Next' : 'Дальше');
    im.src = url; z.classList.add('on'); z.classList.remove('nox'); z.style.background = '';
    arr.forEach(a => { a.hidden = !many; }); dots.hidden = !many || !names.length;
    const dotsUi = () => {
      dots.replaceChildren(...(many ? names : []).map((text, i) => { const b = document.createElement('button'); b.type = 'button'; b.setAttribute('role', 'tab'); b.dataset.zi = i; b.textContent = text; b.setAttribute('aria-selected', String(i === at)); b.className = i === at ? 'on' : ''; return b; }));
      z.dataset.at = many ? at : '';
    };
    dotsUi();
    let k = 1, tx = 0, ty = 0, g = null, lastTap = null, tapT = 0, slideT = 0, gT = 0;
    const pts = new Map(), W = () => z.clientWidth, H = () => z.clientHeight;
    const base = () => { const nw = im.naturalWidth || 16, nh = im.naturalHeight || 9, s0 = Math.min(W() / nw, H() / nh); return {w: nw * s0, h: nh * s0}; };
    const lim = kk => { const b = base(); return {x: Math.max(0, (b.w * kk - W()) / 2), y: Math.max(0, (b.h * kk - H()) / 2)}; };
    const clamp = (v, m, r) => r ? (v > m ? m + (v - m) * 0.3 : v < -m ? -m + (v + m) * 0.3 : v) : Math.max(-m, Math.min(m, v));
    const put = anim => {
      im.style.transition = anim ? 'transform .25s ease' : 'none'; im.classList.add('vzg'); clearTimeout(gT);
      gT = setTimeout(() => { if (!pts.size) im.classList.remove('vzg'); }, 350);
      im.style.transform = `translate(calc(-50% + ${tx}px),calc(-50% + ${ty}px)) scale(${k})`;
    };
    const zoomAt = (nk, px, py, anim) => { const cx = W() / 2, cy = H() / 2; nk = Math.max(1, Math.min(4, nk));
      tx = (px - cx) - ((px - cx) - tx) * nk / k; ty = (py - cy) - ((py - cy) - ty) * nk / k; k = nk; const m = lim(k); tx = clamp(tx, m.x); ty = clamp(ty, m.y); put(anim); };
    const settle = () => { const m = lim(k); tx = clamp(tx, m.x); ty = clamp(ty, m.y); if (k <= 1.001) { k = 1; tx = 0; ty = 0; } put(true); };
    put(false);
    const step = (d, to) => {
      if (!many) return; clearTimeout(slideT); const n = to != null ? to : ((at + d) % L.length + L.length) % L.length; if (n === at) return;
      if (to != null) d = n > at ? 1 : -1;
      k = 1; ty = 0; tx = -d * W(); put(true);
      slideT = setTimeout(() => { at = n; im.src = L[at].url; dotsUi(); tx = d * W(); put(false); void im.offsetWidth; tx = 0; put(true); }, 200);
    };
    const close = izIstorii => {
      if (!z.classList.contains('on')) return;
      z.classList.remove('on'); z.onpointerdown = z.onpointermove = z.onpointerup = z.onpointercancel = z.onwheel = null;
      clearTimeout(tapT); clearTimeout(slideT); z.querySelector('.vzh')?.remove();
      removeEventListener('keydown', key, true); removeEventListener('popstate', pop);
      if (izIstorii !== true && history.state && history.state.vz) history.back();
      if (many && at !== at0 && onPick) onPick(at);
    };
    const key = e => { if (e.key === 'Escape') close(); else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') step(e.key === 'ArrowLeft' ? -1 : 1); else return; e.preventDefault(); e.stopPropagation(); };
    const pop = () => close(true);                            // «назад» на телефоне закрывает просмотр, а не уводит со страницы
    history.pushState({vz: 1}, '', location.href);
    addEventListener('keydown', key, true); addEventListener('popstate', pop);
    bx.onclick = e => { e.stopPropagation(); close(); };
    arr[0].onclick = e => { e.stopPropagation(); step(-1); }; arr[1].onclick = e => { e.stopPropagation(); step(1); };
    dots.onclick = e => { const b = e.target.closest && e.target.closest('[data-zi]'); if (!b) return; e.stopPropagation(); step(0, +b.dataset.zi); };
    z.onpointerdown = e => {
      if (e.target === bx || arr.includes(e.target) || dots.contains(e.target)) return; e.preventDefault(); pts.set(e.pointerId, {x: e.clientX, y: e.clientY});
      if (pts.size === 2) { const [a, b] = [...pts.values()]; g = {pinch: true, d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, k0: k}; }
      else if (pts.size === 1) g = {x0: e.clientX, y0: e.clientY, tx0: tx, ty0: ty, t0: Date.now(), moved: false};
    };
    z.onpointermove = e => {
      if (!pts.has(e.pointerId) || !g) return; pts.set(e.pointerId, {x: e.clientX, y: e.clientY});
      if (g.pinch && pts.size === 2) { const [a, b] = [...pts.values()]; zoomAt(g.k0 * Math.hypot(a.x - b.x, a.y - b.y) / g.d0, (a.x + b.x) / 2, (a.y + b.y) / 2, false); return; }
      if (g.pinch) return;
      const dx = e.clientX - g.x0, dy = e.clientY - g.y0; if (!g.moved && Math.hypot(dx, dy) < 8) return;
      if (!g.moved) { g.moved = true; g.ax = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'; }
      if (k > 1) { const m = lim(k); tx = clamp(g.tx0 + dx, m.x, true); ty = clamp(g.ty0 + dy, m.y, true); put(false); }
      else if (g.ax === 'x') { if (many) { tx = dx; put(false); } }
      else if (dy > 0) { ty = dy; put(false); z.style.background = `rgba(17,17,17,${Math.max(0.35, 1 - dy / 400)})`; }
    };
    z.onpointerup = e => {
      pts.delete(e.pointerId); const g0 = g;
      if (g0 && g0.pinch) { if (!pts.size) g = null; settle(); return; }
      g = null; if (!g0) return;
      if (g0.moved) {
        if (k <= 1 && ty > 110) { close(); return; }
        const dx = e.clientX - g0.x0, dy = e.clientY - g0.y0;
        z.style.background = '';
        if (k <= 1 && g0.ax === 'x' && many && isSwipe(dx, dy, Date.now() - g0.t0)) { step(dx < 0 ? 1 : -1); return; }
        settle(); return;
      }
      const now = Date.now();
      if (lastTap && now - lastTap.t < 300 && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 30) { clearTimeout(tapT); lastTap = null;
        if (k > 1) { k = 1; tx = 0; ty = 0; put(true); } else zoomAt(2.5, e.clientX, e.clientY, true); return; }
      lastTap = {t: now, x: e.clientX, y: e.clientY}; clearTimeout(tapT); tapT = setTimeout(() => z.classList.toggle('nox'), 280);
    };
    z.onpointercancel = e => { pts.delete(e.pointerId); g = null; z.style.background = ''; settle(); };
    z.onwheel = e => { e.preventDefault(); zoomAt(k * (e.deltaY < 0 ? 1.15 : 0.87), e.clientX, e.clientY, false); };
    let seen = false; try { seen = !!localStorage.getItem('remlab-zoom-hint-v2'); } catch (e) {}
    if (!seen && matchMedia('(pointer:coarse)').matches) {
      const h = document.createElement('div'); h.className = 'vzh';
      h.textContent = en ? 'Double tap to zoom · pinch · swipe down to close' : 'Двойной тап: увеличить · щипок · свайп вниз: закрыть';
      z.append(h); setTimeout(() => h.remove(), 3500); try { localStorage.setItem('remlab-zoom-hint-v2', '1'); } catch (e) {}
    }
  }

  return {wire, zoom, isSwipe, panMove, panEnd};
})();
