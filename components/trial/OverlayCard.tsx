"use client";

// Вид «Наложение» страницы проверки владельца (T-20261130-nalozhenie-sluzh): лист и наш план — в ОДНОМ svg друг на друге (рамка `vb` и масштаб листа те же,
// что у «Исходной планировки» и «3D плана» рядом), ползунок прозрачности плана, на весь экран с увеличением (`SheetZoom`), под видом — «Комментарий к наложению»
// → отметка `learn` с началом «Наложение: …» (тот же путь trial_owner_marks → журнал владельца; новой таблицы нет). Нет рамки или лист другой формы — вид не
// рисуется, строка «наложение недоступно». Логика выбора и подписи — `lib/trial/overlay.ts`.

import { useCallback, useState } from "react";
import l from "@/components/trial/landing.module.css";
import c from "@/components/trial/check.module.css";
import { ExpandIcon } from "@/components/trial/PlanEdit2D";
import { SheetZoom } from "@/components/trial/SheetZoom";
import type { TrialOwnerPanel, TrialOwnerPlanView } from "@/contracts/trial";
import { OVERLAY_NA, OVERLAY_TEXT_MAX, onSheet, openingSegment, overlayComment, overlayState } from "@/lib/trial/overlay";
import { sheetRect, type Box } from "@/lib/trial/plan-edit";

type Size = NonNullable<TrialOwnerPlanView["sheetSize"]>;

/** `panel` — как пришла со страницы; план на лист кладёт `onSheet` (найденное положение, T-20261202-6; нет гомографии — панель как есть). */
export function OverlaySvg({ src, panel: given, size, vb, alpha, fixed }: { src: string; panel: TrialOwnerPanel; size: Size; vb: Box; alpha: number; fixed?: boolean }) {
  const panel = onSheet(given);
  const r = sheetRect(panel.sheet!, size);
  return (
    <svg viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`} width={fixed ? vb.w : undefined} height={fixed ? vb.h : undefined} className={fixed ? undefined : c.ovSvg}
      role="img" aria-label="Лист и наш план друг на друге" data-testid="check-overlay-svg">
      <image href={src} x={r.x} y={r.y} width={r.w} height={r.h} preserveAspectRatio="none" />
      <g style={{ opacity: alpha / 100 }} data-testid="check-overlay-plan">
        {panel.walls.map((w, i) => <line key={`w${i}`} x1={w.a[0]} y1={w.a[1]} x2={w.b[0]} y2={w.b[1]} strokeWidth={w.t} className={c.ovWall} />)}
        {panel.rooms.map((q) => <polygon key={q.id} points={q.contour.map((p) => `${p[0]},${p[1]}`).join(" ")} className={c.ovRoom} fill="none" strokeWidth={2} vectorEffect="non-scaling-stroke" />)}
        {panel.openings.map((o) => {
          const g = openingSegment(panel, o);
          return g ? <line key={o.key} x1={g.a[0]} y1={g.a[1]} x2={g.b[0]} y2={g.b[1]} strokeWidth={g.t + 6} className={o.kind === "window" ? c.ovWin : c.ovDoor} /> : null;
        })}
      </g>
    </svg>
  );
}

export function OverlayCard({ src, panel, size, vb, markUrl }: { src: string; panel: TrialOwnerPanel | null; size: TrialOwnerPlanView["sheetSize"]; vb: Box | null; markUrl: string }) {
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const [alpha, setAlpha] = useState(60);
  const [zoom, setZoom] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const st = overlayState(panel, size, nat);
  const closeZoom = useCallback(() => setZoom(false), []);

  const send = useCallback(async () => {
    const comment = overlayComment(text);
    if (!comment) { setMsg({ ok: false, text: "Напишите, что не так на наложении." }); return; }
    setBusy(true); setMsg(null);
    try {
      const res = await fetch(markUrl, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ mark: "learn", comment }) });
      if (!res.ok) throw new Error(String(res.status));
      setText("");
      setMsg({ ok: true, text: "Сохранено: комментарий к наложению ушёл в журнал." });
    } catch { setMsg({ ok: false, text: "Не сохранилось — нажмите ещё раз." }); }
    setBusy(false);
  }, [markUrl, text]);

  return (
    <div className={`${l.card} ${c.box} ${c.mark}`} data-testid="check-overlay">
      <h2>Наложение</h2>
      {/* eslint-disable-next-line @next/next/no-img-element -- только узнать размер листа (тот же адрес, что слева): форма листа решает, показывать ли наложение */}
      {panel?.sheet && size ? <img src={src} alt="" hidden onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} /> : null}
      {st === "wait" ? <p role="status">Загружаю лист…</p> : null}
      {st === "na" ? <p className={c.cap} data-testid="check-overlay-na">{OVERLAY_NA}</p> : null}
      {st === "ok" && panel && size && vb ? (
        <>
          <p>Лист и наш план друг на друге: стены — полосы своей толщины, комнаты — контуры, двери и окна — цветные отрезки.</p>
          <button type="button" className={c.sheet} onClick={() => setZoom(true)} aria-label="Открыть наложение на весь экран" data-testid="check-overlay-open">
            <OverlaySvg src={src} panel={panel} size={size} vb={vb} alpha={alpha} />
            <span className={c.expand} aria-hidden="true"><ExpandIcon /></span>
          </button>
          <label className={c.ovRange}>
            <span>Прозрачность нашего плана: {alpha} %</span>
            <input type="range" min={0} max={100} step={5} value={alpha} onChange={(e) => setAlpha(Number(e.target.value))} data-testid="check-overlay-alpha" />
          </label>
          <textarea value={text} maxLength={OVERLAY_TEXT_MAX} onChange={(e) => setText(e.target.value)} aria-label="Комментарий к наложению"
            placeholder="Что не так на наложении? Например: стена кухни сдвинута вправо" data-testid="overlay-comment" />
          <div className={c.sendRow}>
            <button className={`${l.btn} ${l.btnPrimary}`} type="button" disabled={busy} onClick={() => void send()} data-testid="overlay-send">Отправить</button>
          </div>
          {msg ? <p className={msg.ok ? c.saved : c.err} role={msg.ok ? "status" : "alert"} data-testid="overlay-msg">{msg.text}</p> : null}
          {zoom ? <SheetZoom label="Наложение на весь экран" onClose={closeZoom}
            node={{ w: vb.w, h: vb.h, render: () => <OverlaySvg src={src} panel={panel} size={size} vb={vb} alpha={alpha} fixed /> }} /> : null}
        </>
      ) : null}
    </div>
  );
}
