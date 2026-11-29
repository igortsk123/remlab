"use client";

// Страница итога владельца `/try/<id>/check?o=…` (T-try-etazhi-1, ADR-0498; Э4 плана try-skvoznoy-02, срез С1, макет E4-A — владелец TG 2032/2034):
// строка итога бытовыми словами (прочитано / что сказал сторож / номер записи), лист человека крупно (нажать — на весь экран с увеличением и «где я»),
// справа — как было: тур и, если есть план Этажей, «Посмотреть в 3D» (Planwalk). Пометка «размер не сходится», строка «пока нет».
// Внизу «Комментарий для обучения» → отметка `learn` (журнал владельца, `tools/floorplan/owner_marks.py`) → снова загрузка (Э1) с тем же ключом.
// Ключ владельца `o` — из адреса; сервер сверяет его на каждом запросе (без него — 404). Правка окон и дверей на своём плане — срез С4, не здесь.

import { useCallback, useEffect, useState } from "react";
import l from "@/components/trial/landing.module.css";
import c from "@/components/trial/check.module.css";
import { SheetZoom } from "@/components/trial/SheetZoom";
import { floorplanResult, trialMarkRow, type EtazhiBlock, type FloorplanResult, type TrialMarkRow } from "@/contracts/trial";
import {
  MARK_LABEL, PENDING_TEXT, maybeWrong, okEditKey, ownerSheetHref, readerLine, resultLine, savedLine, scaleSentence, sizeNote, startHref, tourLink, verdictTone,
  viewer3dHref,
} from "@/lib/trial/owner-check";

type Summary = { etazhi: EtazhiBlock | null; scale: FloorplanResult["scale"]; rooms: number; hasPlan: boolean; traceRunId: number | null };
type Load = { kind: "loading" } | { kind: "denied" } | { kind: "error" } | { kind: "ok"; mark: TrialMarkRow | null; summary: Summary | null };

export function OwnerCheck({ id, o, k }: { id: string; o: string; k: string | null }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sheetOk, setSheetOk] = useState(true);
  const [zoom, setZoom] = useState(false);
  const [origin, setOrigin] = useState("");
  const url = `/api/trial/${encodeURIComponent(id)}/mark?o=${encodeURIComponent(o)}`;
  const sheet = ownerSheetHref(id, o);

  useEffect(() => {
    setOrigin(window.location.origin);
    let alive = true;
    void (async () => {
      try {
        const res = await fetch(url, { cache: "no-store" });
        if (res.status === 404) return alive && setLoad({ kind: "denied" });
        if (!res.ok) throw new Error(String(res.status));
        const b = (await res.json()) as { mark?: unknown; summary?: { etazhi?: unknown; scale?: unknown; rooms?: number; hasPlan?: unknown; traceRunId?: unknown } | null };
        const r = b.summary ? floorplanResult.shape.scale.safeParse(b.summary.scale) : null;
        const summary: Summary | null = b.summary && r?.success ? {
          etazhi: (b.summary.etazhi as EtazhiBlock | null) ?? null, scale: r.data, rooms: Number(b.summary.rooms ?? 0),
          hasPlan: b.summary.hasPlan === true, traceRunId: Number.isInteger(b.summary.traceRunId) && (b.summary.traceRunId as number) > 0 ? (b.summary.traceRunId as number) : null,
        } : null;
        const mark = b.mark ? trialMarkRow.parse(b.mark) : null;
        if (alive) setLoad({ kind: "ok", mark, summary });
      } catch { if (alive) setLoad({ kind: "error" }); }
    })();
    return () => { alive = false; };
  }, [url]);

  const send = useCallback(async () => {
    if (!comment.trim()) { setErr("Напишите, что прочитано не так."); return; }
    setBusy(true); setErr(null);
    try {
      const res = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ mark: "learn", comment }) });
      if (!res.ok) throw new Error(String(res.status));
      window.location.assign(startHref(o));
    } catch { setErr("Не сохранилось — нажмите ещё раз."); setBusy(false); }
  }, [url, comment, o]);
  const closeZoom = useCallback(() => setZoom(false), []);

  if (load.kind === "loading") return <div className={c.wrapCheck}><p role="status">Загружаю…</p></div>;
  if (load.kind === "denied") return <div className={c.wrapCheck}><p role="alert" className={c.legacy}>Такой страницы нет.</p></div>;
  if (load.kind === "error") return <div className={c.wrapCheck}><p role="alert" className={c.err}>Не загрузилось. Обновите страницу.</p></div>;

  const { summary, mark } = load;
  const e = summary?.etazhi ?? null;
  const sc = summary ? scaleSentence(summary.scale) : null;
  const note = summary ? sizeNote(summary.scale) : null;
  return (
    <div className={c.wrapCheck} data-testid="owner-check">
      <h1 className={c.srOnly}>Итог проверки листа</h1>
      {e ? (
        <div className={c.verdict} data-tone={verdictTone(e.verdict)} data-testid="check-verdict">
          <p className={c.verdictHead}>{resultLine(e, summary?.traceRunId ?? null)}</p>
          {e.verdictText ? <p className={c.verdictText}>{e.verdictText}</p> : null}
          {e.rules.length ? <ul className={c.rules}>{e.rules.map((r: EtazhiBlock["rules"][number]) => <li key={r.code}><b>{r.code}</b> — {r.text}</li>)}</ul> : null}
          <p className={c.meta} data-testid="check-reader">{readerLine(e)}</p>
        </div>
      ) : <p className={`${l.card} ${c.box} ${c.legacy}`}>{summary ? "Это задание прочитано прежним путём — строки итога нет." : "Результата ещё нет: задание не готово."}</p>}

      <div className={c.pair}>
        <div className={`${l.card} ${c.box}`}>
          <h2 className={c.colHead}>Ваш лист</h2>
          {sheetOk ? (
            <button type="button" className={c.sheet} onClick={() => setZoom(true)} aria-label="Открыть лист на весь экран" data-testid="check-sheet-open">
              {/* eslint-disable-next-line @next/next/no-img-element -- лист задания: свой адрес по ключу владельца, оптимизатор не нужен */}
              <img src={sheet} alt="Лист, который вы загрузили" onError={() => setSheetOk(false)} data-testid="check-sheet" />
              <span className={c.expand} aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg>
              </span>
            </button>
          ) : <p className={c.cap}>Лист не показывается как картинка (файл снят по сроку или это PDF без превью).</p>}
        </div>

        <div className={`${l.card} ${c.box}`}>
          <h2 className={c.colHead}>Ответ</h2>
          <div className={c.answer}>
            {summary?.hasPlan && origin ? (
              <>
                <p>Наш план квартиры в объёме: вид сверху и прогулка внутри.</p>
                <a className={`${l.btn} ${l.btnPrimary}`} href={viewer3dHref(origin, id, o)} target="_blank" rel="noopener noreferrer" data-testid="check-3d">Посмотреть в 3D</a>
                {/* план, не пропущенный проверкой, не скрываем — с пометкой словами сторожа (владелец TG 2037) */}
                {e && maybeWrong(e) ? <p className={c.maybe} data-testid="check-3d-maybe">{maybeWrong(e)}</p> : null}
              </>
            ) : null}
            <p>Тур и вкладка «План квартиры» — лист рядом с построенным: сверьте комнаты и двери.</p>
            {okEditKey(k) ? <a className={`${l.btn} ${summary?.hasPlan ? l.btnSecondary : l.btnPrimary}`} href={tourLink(id, k)} data-testid="check-tour">Открыть тур</a>
              : <p className={c.cap}>Ссылка в тур — по ключу правки.</p>}
          </div>
          {sc?.ok ? <p className={c.scale} data-ok="1" data-testid="check-scale">{sc.text}</p> : null}
          {note ? <p className={c.note} data-testid="check-size-note"><i aria-hidden="true">!</i><span>{note}</span></p>
            : sc && !sc.ok ? <p className={c.scale} data-ok="0" data-testid="check-scale">{sc.text}</p> : null}
          {summary ? <p className={c.cap}>Комнат в ответе: {summary.rooms}. Мебели в этой пробе нет — только стены и комнаты.</p> : null}
          <p className={c.soon} data-testid="check-soon"><b>пока нет</b><span>{PENDING_TEXT}</span></p>
        </div>
      </div>

      <div className={`${l.card} ${c.box} ${c.mark}`}>
        <h2>{MARK_LABEL.learn}</h2>
        <textarea value={comment} maxLength={2000} onChange={(ev) => setComment(ev.target.value)} aria-label="Комментарий для обучения"
          placeholder="Что прочитано не так? Например: на кухне два окна" data-testid="learn-comment" />
        <div className={c.sendRow}>
          <button className={`${l.btn} ${l.btnPrimary}`} type="button" disabled={busy} onClick={() => void send()} data-testid="learn-send">Отправить</button>
        </div>
        {mark ? <p className={c.saved} role="status" data-testid="mark-saved">{savedLine(mark)}</p> : null}
        {err ? <p className={c.err} role="alert">{err}</p> : null}
      </div>

      {zoom ? <SheetZoom src={sheet} onClose={closeZoom} /> : null}
    </div>
  );
}
