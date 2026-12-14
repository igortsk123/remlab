'use strict';
// Шторка товаров на телефоне (владелец TG 3325): поведение перенесено с /demo как есть — `vwEdges`, `vwSheetApply`, `vwSheet`,
// `vwSheetWire` из `flat215-demo`. Свёрнута — видна только шапка (ручка, плашка сумм, чип, кнопка фото); тянется пальцем за шапку
// и за список; рывок — до края; тап по шапке — открыть целиком ↔ свернуть; список крутится только у полностью открытой.
const Sh = (() => {
  const TEL = '(max-width:700px)';
  const MALY = '(max-width:700px) and (max-height:620px), (max-width:700px) and (max-device-height:700px)';   // как на /demo (iPhone SE)
  const g = id => document.getElementById(id);
  const tel = () => matchMedia(TEL).matches;
  const V = {vis: null, movedAt: 0, dragEndAt: 0, st: null};

  // свёрнутая = всё выше прокручиваемого списка + нижний отступ телефона; полная — до верха экрана
  function edges() {
    const H = Math.round((window.visualViewport && visualViewport.height) || window.innerHeight);
    const sd = g('panel'), sc = g('scroll');
    const niz = parseFloat(getComputedStyle(sd).paddingBottom) || 0;
    const min = Math.round(sc.getBoundingClientRect().top - sd.getBoundingClientRect().top + niz);
    const max = Math.max(min + 120, H - (g('sat').offsetHeight || 0));
    return {H, min, max};
  }
  const mid = e => Math.max(e.min + 60, Math.min(e.max, Math.round(e.min + (e.max - e.min) * 0.45)));

  function apply(vis, anim) {
    const sd = g('panel'); if (!sd || !tel()) return;
    const e = edges(), was = V.vis, app = g('app');
    V.vis = vis;
    if (Math.abs((parseFloat(sd.style.height) || 0) - e.max) > 1) sd.style.height = e.max + 'px';
    if (anim && Math.abs((was || 0) - vis) > 2) V.movedAt = performance.now();
    sd.style.transition = anim ? '' : 'none';
    sd.style.transform = `translateY(${Math.round(e.max - vis)}px)`;
    // кнопки комнаты и лицо риелтора едут над верхом шторки; у высоко поднятой — убраны
    app.style.setProperty('--dy', Math.max(0, Math.round(vis - e.min)) + 'px');
    app.classList.toggle('sh-high', e.H - vis < 230);
    const pos = vis <= e.min + 4 ? 0 : vis >= e.max - 4 ? 3 : 2;
    if (sd.dataset.pos !== String(pos)) { sd.dataset.pos = String(pos); state(pos); }
  }

  let chip = () => '', svernut = '';
  function state(pos) {
    const gr = g('grip'), sc = g('scroll');
    gr.setAttribute('aria-expanded', String(pos > 0));
    g('gchip').textContent = pos === 3 ? svernut : chip();
    sc.style.overflowY = pos === 3 ? 'auto' : 'hidden';
    sc.style.touchAction = pos === 3 ? 'pan-y' : 'none';
    g('xsh').hidden = pos !== 3;
  }

  const skryta = sd => !!sd.getClientRects && !sd.getClientRects().length;   // display:none — мерить нечего, вышла бы за экран

  // 0 — свернуть, 2 — средняя, 3 — до верха; без числа (тап по ручке) — открыть целиком ↔ свернуть
  function set(pos) {
    const sd = g('panel'); if (!sd || !tel()) return;
    const e = edges();
    if (pos === undefined) pos = +sd.dataset.pos === 3 ? 0 : 3;
    if (pos === 0) g('scroll').scrollTop = 0;
    if (skryta(sd)) { sd.dataset.pos = String(pos); return; }   // колонку закрыло окно подбора: положение применит layout()
    apply(pos <= 0 ? e.min : pos >= 3 ? e.max : mid(e), true);
  }

  // после каждой перерисовки и смены размеров: высота шапки могла измениться, положение шторки — сохранить
  function layout() {
    const sd = g('panel'), app = g('app'); if (!sd || app.hidden || skryta(sd)) return;
    const cta = g('snap'), row = g('sumrow'), vtop = g('vtop'), niz = document.querySelector('.bottom');
    const ico = tel() && matchMedia(MALY).matches;
    const kuda = !tel() ? niz : ico ? row : vtop;               // на телефоне кнопка фото — в шапке шторки, как на /demo
    if (cta.parentElement !== kuda) kuda.append(cta);
    app.classList.toggle('sh-small', ico);
    if (!tel()) { sd.style.height = sd.style.transform = sd.style.transition = ''; app.style.removeProperty('--vsh'); app.style.removeProperty('--dy'); app.classList.remove('sh-high'); const sc = g('scroll'); sc.style.overflowY = sc.style.touchAction = ''; g('xsh').hidden = true; return; }
    const e = edges(); sd.style.height = e.max + 'px';
    app.style.setProperty('--vsh', e.min + 'px');
    const pos = +sd.dataset.pos || 0;
    apply(pos === 0 ? e.min : pos === 3 ? e.max : Math.max(e.min, Math.min(e.max, V.vis || e.min)), false);
    state(+sd.dataset.pos || 0);
  }

  function texts(chipFn, svernutText) { chip = chipFn; svernut = svernutText; }

  function wire() {
    const sd = g('panel'), sc = g('scroll'), grip = g('grip'), vtop = g('vtop'), row = g('sumrow');
    const heads = [g('vpill'), row, grip, vtop];
    const own = t => t && t.closest && t.closest('#snap');
    let st = null;
    const begin = (y, id, fromGrip) => { st = {y0: y, vis0: V.vis || edges().min, id, grip: fromGrip, moved: false, smp: [[performance.now(), y]]}; };
    const drag = y => {
      const e = edges(); let vis = st.vis0 - (y - st.y0);
      if (vis > e.max) vis = e.max + (vis - e.max) * 0.3; else if (vis < e.min) vis = e.min - (e.min - vis) * 0.3;   // резинка за краями
      st.moved = true; st.smp.push([performance.now(), y]); if (st.smp.length > 8) st.smp.shift(); apply(vis, false);
    };
    const end = cancel => {
      const s0 = st; st = null; if (!s0 || !s0.moved) return;
      V.dragEndAt = performance.now();
      const e = edges(), now = performance.now(), a = s0.smp.find(p => now - p[0] <= 100) || s0.smp[0], b = s0.smp[s0.smp.length - 1];
      const v = cancel ? 0 : (b[1] - a[1]) / Math.max(1, b[0] - a[0]);   // px/мс, плюс — вниз
      let vis = V.vis;
      if (v > 0.5) vis = e.min; else if (v < -0.5) vis = e.max;
      if (vis <= e.min + 4) sc.scrollTop = 0;
      apply(Math.max(e.min, Math.min(e.max, vis)), true);
    };
    heads.forEach(h => {
      // палец должен быть на самой шапке: телефон «подгоняет» касание рядом с ней (замер /demo)
      h.addEventListener('pointerdown', e => {
        const r = h.getBoundingClientRect(), on = e.clientY >= r.top - 2 && e.clientY <= r.bottom + 2 && e.clientX >= r.left - 2 && e.clientX <= r.right + 2;
        h._downAt = on ? performance.now() : 0; if (!on || !tel() || st) return;
        begin(e.clientY, e.pointerId, true); if (h !== vtop && h !== row) try { h.setPointerCapture(e.pointerId); } catch (_) {}
      });
      h.addEventListener('pointermove', e => {
        if (!st || e.pointerId !== st.id) return; if (!st.moved && Math.abs(e.clientY - st.y0) < 6) return;
        if (!st.moved) try { h.setPointerCapture(e.pointerId); } catch (_) {}
        drag(e.clientY);
      });
      h.addEventListener('pointerup', e => { if (st && e.pointerId === st.id) end(false); });
      // потерю захвата считаем только свою: у пальца захват сперва на вложенном элементе, его потеря всплывает сюда и обрывала жест
      ['pointercancel', 'lostpointercapture'].forEach(n => h.addEventListener(n, e => { if (n === 'lostpointercapture' && e.target !== h) return; if (st && st.grip && e.pointerId === st.id) end(true); }));
      h.addEventListener('click', e => {
        if (!tel() || own(e.target)) return;
        const now = performance.now();
        if (now - V.dragEndAt < 350 || now - V.movedAt < 450) { e.preventDefault(); return; }   // клик в конце перетаскивания — не тап
        const down = h._downAt; h._downAt = 0; if (e.detail !== 0 && !(down && now - down < 1500)) return;
        set();
      });
    });
    // пока шторка едет, нажатия по списку и кнопке фото не проходят
    sc.addEventListener('click', e => { if (tel() && performance.now() - V.movedAt < 450) { e.stopPropagation(); e.preventDefault(); } }, {capture: true});
    g('snap').addEventListener('click', e => { if (tel() && (performance.now() - V.movedAt < 450 || performance.now() - V.dragEndAt < 350)) { e.stopImmediatePropagation(); e.preventDefault(); } }, {capture: true});
    // список — сенсорные события: «тянуть шторку или крутить список» решается до прокрутки
    sc.addEventListener('touchstart', e => { if (!tel() || st || e.touches.length > 1) return; begin(e.touches[0].clientY, 'touch', false); st.taken = false; }, {passive: true});
    sc.addEventListener('touchmove', e => {
      if (!st || st.grip) return; if (e.touches.length > 1) { end(true); return; }
      const y = e.touches[0].clientY, dy = y - st.y0, full = +sd.dataset.pos === 3;
      if (!st.taken) {
        if (Math.abs(dy) < 6) return;
        if (full && !(sc.scrollTop <= 0 && dy > 0)) { st = null; return; }   // открытая: вниз от начала — шторка, иначе список
        st.taken = true;
      }
      if (e.cancelable) e.preventDefault(); drag(y);
    }, {passive: false});
    sc.addEventListener('touchend', () => { if (st && !st.grip) end(false); });
    sc.addEventListener('touchcancel', () => { if (st && !st.grip) end(true); });
    g('xsh').onclick = () => set(0);
    const rl = () => { if (!st) layout(); };
    addEventListener('resize', rl); if (window.visualViewport) visualViewport.addEventListener('resize', rl);
  }

  return {tel, set, layout, texts, wire};
})();
