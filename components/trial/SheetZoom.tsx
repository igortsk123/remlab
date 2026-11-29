"use client";

// Лист человека на весь экран (страница итога Э4, план try-skvoznoy-02, С1; макет remlab-logs/try-E4-maket/E4-A.html): увеличение кнопками «− / +»,
// колесом и двумя пальцами, сдвиг перетаскиванием, рамка «где я» на маленьком листе в углу. Закрыть — «✕» или Esc. Картинка — та же, что слева
// (по ключу владельца `o`); ничего не пишет и не шлёт. С4: то же окно и для нашего плана (`node` — рисунок SVG размером w×h, `render(fit)` получает
// масштаб «вписать», чтобы подписи были читаемы; рисунок векторный — при увеличении чёткий).

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import c from "@/components/trial/check.module.css";

type View = { z: number; tx: number; ty: number };
type Size = { w: number; h: number };
const ZMIN = 1;
const ZMAX = 8;
const STEP = 1.5;
const MINI = 112;

/** Сдвиг по одной оси: картинка меньше окна — по центру; больше — без пустоты у краёв. */
const axis = (t: number, size: number, view: number): number => (size <= view ? (view - size) / 2 : Math.min(0, Math.max(view - size, t)));

type Node = { w: number; h: number; render: (fit: number) => ReactNode };

export function SheetZoom({ src, node, label = "Лист на весь экран", onClose }: { src?: string; node?: Node; label?: string; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [nat, setNat] = useState<Size | null>(node ? { w: node.w, h: node.h } : null);
  const [vp, setVp] = useState<Size>({ w: 0, h: 0 });
  const [v, setV] = useState<View>({ z: ZMIN, tx: 0, ty: 0 });
  const ptrs = useRef(new Map<number, { x: number; y: number }>());
  const gap = useRef<number | null>(null);

  useEffect(() => {
    const size = () => { const r = box.current?.getBoundingClientRect(); if (r) setVp({ w: r.width, h: r.height }); };
    size();
    window.addEventListener("resize", size);
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    const was = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("resize", size); window.removeEventListener("keydown", key); document.body.style.overflow = was; };
  }, [onClose]);

  const fit = nat && vp.w ? Math.min(vp.w / nat.w, vp.h / nat.h) : 1;
  const clamp = useCallback((n: View): View => {
    if (!nat) return n;
    const s = fit * n.z;
    return { z: n.z, tx: axis(n.tx, nat.w * s, vp.w), ty: axis(n.ty, nat.h * s, vp.h) };
  }, [nat, fit, vp]);
  useEffect(() => { setV((o) => clamp(o)); }, [clamp]);

  /** Увеличение к точке (px, py) окна: точка под пальцем остаётся на месте. */
  const zoomAt = useCallback((z: number, px: number, py: number) => setV((o) => {
    const nz = Math.min(ZMAX, Math.max(ZMIN, z));
    const k = nz / o.z;
    return clamp({ z: nz, tx: px - (px - o.tx) * k, ty: py - (py - o.ty) * k });
  }), [clamp]);
  const local = (e: { clientX: number; clientY: number }) => {
    const r = box.current?.getBoundingClientRect();
    return { x: e.clientX - (r?.left ?? 0), y: e.clientY - (r?.top ?? 0) };
  };

  const s = fit * v.z;
  // рамка «где я»: видимая часть листа в точках картинки → на маленький лист
  const mk = nat ? Math.min(MINI / nat.w, MINI / nat.h) : 0;
  const seen = nat ? {
    x0: Math.max(0, -v.tx / s), y0: Math.max(0, -v.ty / s),
    x1: Math.min(nat.w, (vp.w - v.tx) / s), y1: Math.min(nat.h, (vp.h - v.ty) / s),
  } : null;

  return (
    <div className={c.zoom} role="dialog" aria-modal="true" aria-label={label} data-testid={node ? "plan-zoom" : "sheet-zoom"}>
      <div
        ref={box}
        className={c.zoomStage}
        onWheel={(e) => { const p = local(e); zoomAt(v.z * (e.deltaY < 0 ? 1.2 : 1 / 1.2), p.x, p.y); }}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); ptrs.current.set(e.pointerId, local(e)); gap.current = null; }}
        onPointerMove={(e) => {
          const was = ptrs.current.get(e.pointerId);
          if (!was) return;
          const now = local(e);
          ptrs.current.set(e.pointerId, now);
          const all = [...ptrs.current.values()];
          if (all.length === 1) { setV((o) => clamp({ z: o.z, tx: o.tx + now.x - was.x, ty: o.ty + now.y - was.y })); return; }
          const [a, b] = all as [{ x: number; y: number }, { x: number; y: number }];
          const d = Math.hypot(a.x - b.x, a.y - b.y);
          if (gap.current && d > 0) zoomAt(v.z * (d / gap.current), (a.x + b.x) / 2, (a.y + b.y) / 2);
          gap.current = d;
        }}
        onPointerUp={(e) => { ptrs.current.delete(e.pointerId); gap.current = null; }}
        onPointerCancel={(e) => { ptrs.current.delete(e.pointerId); gap.current = null; }}
      >
        {node && nat ? (
          <div className={c.zoomImg} style={{ width: nat.w, height: nat.h, transform: `translate(${v.tx}px, ${v.ty}px) scale(${s})` }}>{node.render(fit)}</div>
        ) : (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- лист задания: свой адрес по ключу, оптимизатор не нужен */}
            <img
              src={src}
              alt="Лист, который вы загрузили"
              draggable={false}
              className={c.zoomImg}
              onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              // maxWidth/maxHeight — в самом элементе: общее `img { max-width: 100% }` сжимало лист до ширины телефона (кадр e2e 375×667)
              style={nat ? { width: nat.w, height: nat.h, maxWidth: "none", maxHeight: "none", transform:`translate(${v.tx}px, ${v.ty}px) scale(${s})` } : { visibility: "hidden" }}
            />
          </>
        )}
      </div>
      <div className={c.zbar}>
        <button type="button" className={c.zbtn} aria-label="Уменьшить" disabled={v.z <= ZMIN} onClick={() => zoomAt(v.z / STEP, vp.w / 2, vp.h / 2)}>−</button>
        <span className={c.zpct} data-testid="sheet-zoom-pct">{Math.round(v.z * 100)} %</span>
        <button type="button" className={c.zbtn} aria-label="Увеличить" disabled={v.z >= ZMAX} onClick={() => zoomAt(v.z * STEP, vp.w / 2, vp.h / 2)} data-testid="sheet-zoom-in">+</button>
        <button type="button" className={c.zbtn} aria-label="Закрыть" onClick={onClose} data-testid="sheet-zoom-close">✕</button>
      </div>
      {nat && seen && v.z > ZMIN ? (
        <div className={c.zmini} style={{ width: nat.w * mk, height: nat.h * mk }} aria-hidden="true">
          {node ? <div style={{ width: nat.w, height: nat.h, transform: `scale(${mk})`, transformOrigin: "0 0" }}>{node.render(fit)}</div> : (
            // eslint-disable-next-line @next/next/no-img-element -- тот же лист маленьким
            <img src={src} alt="" draggable={false} />
          )}
          <b style={{ left: seen.x0 * mk, top: seen.y0 * mk, width: (seen.x1 - seen.x0) * mk, height: (seen.y1 - seen.y0) * mk }} />
        </div>
      ) : null}
    </div>
  );
}
