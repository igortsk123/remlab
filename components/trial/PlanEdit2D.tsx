"use client";

// Наш план квартиры на странице итога Э4 и правка окон и дверей владельцем (план try-skvoznoy-02, срез С4; T-try-S4; макет remlab-logs/try-s4-maket,
// владелец TG 2032 «A», TG 2034 — стены не правятся). Окно/дверь: нажать → выбрать; сдвиг и ширина кнопками или пальцем вдоль стены; «Удалить»;
// «+ Окно / + Дверь» → нажать на стену (окно — только наружная). Правки копятся; «Сохранить» — одна пересборка плана и 3D со всеми правками
// (`onSave`, страница шлёт `owner-opening-edit`). Подписи комнат — имя и площадь из плана для 3D (одно число с Planwalk). Рисунок — в той же
// рамке `vb`, что лист слева (один масштаб); значок в углу — план на весь экран (`SheetZoom`). Логика — `lib/trial/plan-edit.ts`.

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/plan-edit.module.css";
import { SheetZoom } from "@/components/trial/SheetZoom";
import type { TrialOwnerPanel } from "@/contracts/trial";
import {
  NAME, STEP_CM, addAt, areaText, at, centerOf, doorArc, doorLeaves, geo, initOps, isChanged, moveBy, newKey, placeLabels, saveChunks, touched, wallWord, widen,
  type Box, type Geo, type Op, type OpOut, type Pt,
} from "@/lib/trial/plan-edit";
import { wallShapes } from "@/lib/trial/wall-shapes";

type Mode = "door" | "window" | null;
const P = (q: Pt): string => `${q[0].toFixed(1)} ${q[1].toFixed(1)}`;
const band = (g: Geo, s0: number, w: number, half: number): string =>
  [at(g, s0, -half), at(g, s0 + w, -half), at(g, s0 + w, half), at(g, s0, half)].map(P).join(" ");

export const ExpandIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
    <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
  </svg>
);
const Plus = () => (
  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M7 1v12M1 7h12" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" /></svg>
);

type SvgProps = {
  panel: TrialOwnerPanel; gs: Geo[]; vb: Box; ops: Op[]; sel: string | null; mode: Mode; k: number; fontPx: number;
  size?: { w: number; h: number }; onOp?: (key: string, ev: React.PointerEvent<SVGElement>) => void; onWall?: (i: number, ev: React.MouseEvent<SVGElement>) => void;
  svgRef?: React.Ref<SVGSVGElement>;
};

/** Рисунок плана: комнаты, стены, проёмы (правленые — цветом правки, где были — пунктиром, снятые — крестиком), подписи, выбранный проём. */
export function PlanSvg({ panel, gs, vb, ops, sel, mode, k, fontPx, size, onOp, onWall, svgRef }: SvgProps) {
  const cen = centerOf(vb);
  const live = ops.filter((o) => !o.removed);
  const arcs = live.filter((o) => o.kind === "door").map((o) => ({ c: at(gs[o.wall]!, o.t - o.w / 2), r: o.w }));
  const fs = { n: fontPx * k, a: fontPx * 0.82 * k };
  const line = Math.max(3, 1.6 * k), bold = Math.max(5, 2.6 * k);
  const symbol = (o: Op, cls: string, wd: number): ReactNode => {
    const g = gs[o.wall]!, s0 = o.t - o.w / 2;
    const gap = <polygon points={band(g, s0, o.w, g.t / 2 + 1.5)} className={s.gap} />;
    if (o.kind === "window") {
      const d = g.t / 3, h = g.t / 2;
      return <>{gap}<path className={cls} strokeWidth={wd} fill="none"
        d={`M${P(at(g, s0, -d))}L${P(at(g, s0 + o.w, -d))}M${P(at(g, s0, d))}L${P(at(g, s0 + o.w, d))}M${P(at(g, s0, -h))}L${P(at(g, s0, h))}M${P(at(g, s0 + o.w, -h))}L${P(at(g, s0 + o.w, h))}`} /></>;
    }
    const h = g.t / 2 + 4, jambs = `M${P(at(g, s0, -h))}L${P(at(g, s0, h))}M${P(at(g, s0 + o.w, -h))}L${P(at(g, s0 + o.w, h))}`;   // торцы проёма
    if (o.kind === "opening") return <>{gap}<path className={cls} strokeWidth={wd} fill="none" d={jambs} /></>;
    const leaves = doorLeaves(g, o, cen, undefined, undefined, panel.rooms);                // сторона и петля — из итога (с листа или по правилу), нет поля — запасное правило (старые задания)
    return <>{gap}<path className={cls} strokeWidth={wd} fill="none" data-swing={o.swing ? `${o.swing.side}${o.swing.hinge ?? ""}` : undefined}
      data-leaves={leaves.length} d={leaves.length ? leaves.map(([a, e]) => `M${P(a)}L${P(e)}`).join("") : jambs} /></>;
  };
  const so = live.find((o) => o.key === sel) ?? null;
  const labels = placeLabels(panel.rooms.map((r) => ({ contour: r.contour, name: r.name, area: r.areaM2 ? areaText(r.areaM2) : null })), arcs, fs, gs);
  return (
    <svg ref={svgRef} viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`} xmlns="http://www.w3.org/2000/svg" role="img" aria-label="План квартиры"
      {...(size ? { width: size.w, height: size.h } : {})}>
      {panel.rooms.map((r) => <polygon key={r.id} points={r.contour.map(P).join(" ")} className={s.room} />)}
      {mode ? gs.map((g, i) => (mode === "window" && !g.exterior ? null
        : <path key={`h${i}`} d={`M${P(g.a)}L${P(g.b)}`} className={s.hintWall} strokeWidth={g.t + 26} strokeLinecap="round" />)) : null}
      <path className={s.wall} data-walls={gs.length} d={wallShapes(gs).map((q) => `M${q.map(P).join("L")}Z`).join("")} />
      {live.map((o) => {
        const ed = isChanged(o);
        const og = o.orig ? gs[o.orig.wall]! : null;
        return (
          <g key={o.key} data-op={o.key} data-kind={o.kind} data-edited={ed ? "1" : undefined}>
            {ed && o.orig && og ? <polygon points={band(og, o.orig.t - o.orig.w / 2, o.orig.w, og.t / 2 + 6)} className={s.was} strokeWidth={line * 0.8}
              strokeDasharray={`${line * 2.2} ${line * 1.8}`} /> : null}
            {symbol(o, ed ? s.ed! : o.kind === "window" ? s.win! : s.door!, ed ? bold : line)}
          </g>
        );
      })}
      {ops.filter((o) => o.removed && o.orig).map((o) => {
        const g = gs[o.orig!.wall]!, m = at(g, o.orig!.t), c = 11 * Math.max(1, k / 2.5);
        return (
          <g key={`d${o.key}`} data-removed={o.key}>
            <polygon points={band(g, o.orig!.t - o.orig!.w / 2, o.orig!.w, g.t / 2 + 8)} className={s.del} strokeWidth={line * 0.8} strokeDasharray={`${line * 2.2} ${line * 1.8}`} />
            <path d={`M${m[0] - c} ${m[1] - c}l${2 * c} ${2 * c}M${m[0] + c} ${m[1] - c}l${-2 * c} ${2 * c}`} className={s.cross} strokeWidth={bold} strokeLinecap="round" />
          </g>
        );
      })}
      {panel.rooms.map((r, i) => {
        const L = labels[i];
        return (
          <g key={`l${r.id}`} data-room={r.srcId}>
            {L?.lines.map((ln, n) => (
              <text key={n} className={`${ln.area ? s.ra : s.rn}${L.halo ? ` ${s.halo}` : ""}`} x={L.p[0]} y={L.p[1] + ln.dy} textAnchor="middle"
                fontSize={ln.size.toFixed(1)} strokeWidth={L.halo ? (ln.size * 0.28).toFixed(1) : undefined}
                transform={L.rot ? `rotate(-90 ${L.p[0]} ${L.p[1]})` : undefined} data-area={ln.area ? r.areaM2 : undefined}>{ln.s}</text>
            ))}
          </g>
        );
      })}
      {so ? (() => {
        const g = gs[so.wall]!, s0 = so.t - so.w / 2, m = at(g, so.t);
        const ang = (Math.atan2(g.u[1], g.u[0]) * 180) / Math.PI, half = Math.max(22, 9 * k), r = Math.max(9, 5 * k);
        const inw = so.kind === "door" ? doorArc(g, so, cen).nn
          : (cen[0] - m[0]) * g.n[0] + (cen[1] - m[1]) * g.n[1] >= 0 ? g.n : ([-g.n[0], -g.n[1]] as Pt);
        const out: Pt = [-inw[0], -inw[1]], vert = Math.abs(out[0]) > Math.abs(out[1]), fw = fs.n;
        const lab: Pt = [m[0] + out[0] * (half + 12 + (vert ? 0 : fw * 0.4)), m[1] + out[1] * (half + 12 + (vert ? 0 : fw * 0.4))];
        return (
          <g data-selected={so.key}>
            <polygon points={band(g, s0, so.w, half)} className={s.selBand} strokeWidth={line} strokeDasharray={`${line * 3} ${line * 2}`} />
            {[at(g, s0), at(g, s0 + so.w)].map((q, i) => <circle key={i} cx={q[0]} cy={q[1]} r={r} className={s.knob} strokeWidth={r * 0.45} />)}
            <g transform={`translate(${m[0]} ${m[1]}) rotate(${ang}) scale(${Math.max(1, k / 2.2)})`}>
              <circle r="17" className={s.grip} /><path d="M-10 0l7-6v12zM10 0l-7-6v12z" className={s.gripArrow} />
            </g>
            <text className={s.rw} x={lab[0]} y={lab[1] + fw * 0.35} textAnchor={vert ? (out[0] > 0 ? "start" : "end") : "middle"} fontSize={fw}
              data-testid="plan-sel-width">{Math.round(so.w)} см</text>
          </g>
        );
      })() : null}
      {onOp && !mode ? live.map((o) => {
        const g = gs[o.wall]!, ext = Math.max(20, 10 * k);
        return <polygon key={`x${o.key}`} points={band(g, o.t - o.w / 2 - ext, o.w + 2 * ext, Math.max(40, 22 * k))} className={s.hit}
          data-hit={o.key} onPointerDown={(e) => onOp(o.key, e)} />;
      }) : null}
      {onWall && mode ? gs.map((g, i) => (mode === "door" || g.exterior
        ? <path key={`y${i}`} d={`M${P(g.a)}L${P(g.b)}`} className={s.hitWall} strokeWidth={Math.max(70, 36 * k)} data-wall={i} onClick={(e) => onWall(i, e)} />
        : null)) : null}
    </svg>
  );
}

type Props = {
  panel: TrialOwnerPanel; vb: Box; busy: boolean;
  /** «Сохранить»: куски правок → true, если приняты (страница ждёт пересборку). */
  onSave: (chunks: OpOut[][]) => Promise<boolean>;
  head: ReactNode;
};

export function PlanEdit2D({ panel, vb, busy, onSave, head }: Props) {
  const gs = useMemo(() => panel.walls.map(geo), [panel]);
  const [ops, setOps] = useState<Op[]>(() => initOps(panel));
  const [sel, setSel] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>(null);
  const [saving, setSaving] = useState(false);
  const [zoom, setZoom] = useState(false);
  const [boxPx, setBoxPx] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ key: string; x0: number; y0: number; t0: number; moved: boolean } | null>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setBoxPx(el.getBoundingClientRect().width));
    ro.observe(el);
    setBoxPx(el.getBoundingClientRect().width);
    return () => ro.disconnect();
  }, []);
  const k = boxPx > 0 ? vb.w / boxPx : vb.w / 500;           // см в пикселе экрана
  const fontPx = boxPx && boxPx < 500 ? 11 : 13;
  const lock = busy || saving;
  const n = touched(ops).length;
  const so = ops.find((o) => o.key === sel && !o.removed) ?? null;
  const cen = centerOf(vb);
  const upd = useCallback((key: string, f: (o: Op) => Op) => setOps((all) => all.map((o) => (o.key === key ? f(o) : o))), []);

  /** Точка экрана → см плана. */
  const toCm = (x: number, y: number): Pt | null => {
    const el = svg.current, m = el?.getScreenCTM();
    if (!el || !m) return null;
    const p = new DOMPoint(x, y).matrixTransform(m.inverse());
    return [p.x, p.y];
  };
  const onOp = (key: string, e: React.PointerEvent<SVGElement>) => {
    if (lock) return;
    if (sel !== key) { setSel(key); return; }
    const o = ops.find((x) => x.key === key);
    if (!o) return;
    (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
    drag.current = { key, x0: e.clientX, y0: e.clientY, t0: o.t, moved: false };
  };
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current, m = svg.current?.getScreenCTM();
    if (!d || !m) return;
    const o = ops.find((x) => x.key === d.key);
    if (!o) return;
    const g = gs[o.wall]!, kk = 1 / (m.a || 1);
    const along = ((e.clientX - d.x0) * g.u[0] + (e.clientY - d.y0) * g.u[1]) * kk;
    d.moved = true;
    upd(d.key, (x) => moveBy({ ...x, t: d.t0 }, gs, along));
  };
  const onWall = (i: number, e: React.MouseEvent<SVGElement>) => {
    if (!mode || lock) return;
    const p = toCm(e.clientX, e.clientY);
    const o = p ? addAt(gs, i, p, mode, newKey()) : null;
    if (!o) return;
    setOps((all) => [...all, o]); setSel(o.key); setMode(null);
  };
  const save = async () => {
    setSaving(true); setSel(null); setMode(null);
    try { await onSave(saveChunks(ops, gs)); } finally { setSaving(false); }
  };
  const reset = () => { setOps(initOps(panel)); setSel(null); };

  const svgProps = { panel, gs, vb, ops, sel, mode, fontPx };
  return (
    <>
      <div className={s.head}>
        {head}
        <div className={s.chips}>
          {(["window", "door"] as const).map((kd) => (
            <button key={kd} type="button" className={s.chip} aria-pressed={mode === kd} disabled={lock}
              onClick={() => { setMode(mode === kd ? null : kd); setSel(null); }} data-testid={`plan-add-${kd}`}><Plus />{NAME[kd]}</button>
          ))}
        </div>
      </div>
      <div ref={box} className={s.pic} data-busy={lock ? "1" : "0"} onPointerMove={onMove}
        onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }} data-testid="plan-2d">
        <PlanSvg {...svgProps} k={k} svgRef={svg} onOp={lock ? undefined : onOp} onWall={lock ? undefined : onWall} />
        <button type="button" className={s.expand} onClick={() => setZoom(true)} aria-label="Открыть план на весь экран" data-testid="plan-zoom-open"><ExpandIcon /></button>
      </div>
      <div className={s.legend}>
        <span><i className={s.lw} />окно</span><span><i className={s.ld} />дверь</span>{n ? <span><i className={s.le} />ваша правка</span> : null}
      </div>

      {lock ? (
        <div className={`${s.bar} ${s.rebuild}`} role="status" data-testid="plan-rebuild">
          <span className={s.spin} aria-hidden="true" />
          <div><b>Пересобираем план и 3D с вашими правками</b>
            <span>Одна пересборка на все правки сразу — обычно несколько минут. Страницу можно закрыть.</span></div>
        </div>
      ) : mode ? (
        <div className={`${s.bar} ${s.addbar}`} data-testid="plan-addbar">
          <span><b>{mode === "window" ? "Новое окно" : "Новая дверь"}</b> — нажмите на {mode === "window" ? "наружную стену" : "стену"}, где {mode === "window" ? "оно" : "она"} есть на листе</span>
          <button type="button" onClick={() => setMode(null)}>Отмена</button>
        </div>
      ) : so ? (
        <div className={s.bar} data-testid="plan-editbar">
          <div className={s.eh}><b>{NAME[so.kind]}</b><span>{Math.round(so.w)} см · {wallWord(gs[so.wall]!, cen)}</span>
            <button type="button" className={s.x} onClick={() => setSel(null)} aria-label="Готово">✕</button></div>
          <div className={s.ctrls}>
            <div className={s.grp}><span>Сдвиг</span>
              <button type="button" aria-label="Сдвинуть назад" onClick={() => upd(so.key, (o) => moveBy(o, gs, -STEP_CM))} data-testid="plan-move-back">‹</button>
              <button type="button" aria-label="Сдвинуть вперёд" onClick={() => upd(so.key, (o) => moveBy(o, gs, STEP_CM))} data-testid="plan-move-fwd">›</button></div>
            <div className={s.grp}><span>Ширина</span>
              <button type="button" aria-label="Уже" onClick={() => upd(so.key, (o) => widen(o, gs, -STEP_CM))} data-testid="plan-narrow">−</button>
              <output data-testid="plan-width">{Math.round(so.w)} см</output>
              <button type="button" aria-label="Шире" onClick={() => upd(so.key, (o) => widen(o, gs, STEP_CM))} data-testid="plan-wide">+</button></div>
            <button type="button" className={s.delBtn} onClick={() => { upd(so.key, (o) => ({ ...o, removed: true })); setSel(null); }} data-testid="plan-delete">Удалить</button>
          </div>
          <p className={s.eh2}>Или пальцем: тяните {so.kind === "window" ? "окно" : "дверь"} вдоль стены.</p>
        </div>
      ) : !n ? (
        <p className={s.hint}>Нажмите на окно или дверь, чтобы сдвинуть, изменить ширину или удалить. Нет нужного — «+ Окно» или «+ Дверь». Стены не меняются.</p>
      ) : null}
      {n && !mode && !lock ? (
        <div className={s.savebar} data-testid="plan-savebar">
          <div className={s.st}><b>Правок: {n}</b><span>Сохраним все разом и пересоберём план и 3D один раз.</span></div>
          <div className={s.sb}>
            <button type="button" className={`${l.btn} ${l.btnPrimary}`} onClick={() => void save()} data-testid="plan-save">Сохранить</button>
            <button type="button" className={s.lnk} onClick={reset} data-testid="plan-reset">Отменить всё</button>
          </div>
        </div>
      ) : null}
      {zoom ? (
        <SheetZoom label="План на весь экран" onClose={() => setZoom(false)}
          node={{ w: vb.w, h: vb.h, render: (fit) => <PlanSvg {...svgProps} k={1 / fit} size={{ w: vb.w, h: vb.h }} /> }} />
      ) : null}
    </>
  );
}
