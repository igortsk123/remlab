"use client";

// Страница итога владельца `/try/<id>/check?o=…` (T-try-etazhi-1, ADR-0498; Э4 плана try-skvoznoy-02, срез С1, макет E4-A — владелец TG 2032/2034):
// строка итога бытовыми словами (прочитано / что сказал сторож / номер записи), лист человека крупно (нажать — на весь экран с увеличением и «где я»),
// справа — как было: тур и, если есть план Этажей, «Посмотреть в 3D» (Planwalk). Пометка «размер не сходится» (строки «пока нет: правка стен» нет — тяга стены сохраняется, S4, проверено на стенде 30.11).
// Внизу «Общий комментарий» (раньше «Комментарий для обучения») → отметка `learn` (журнал владельца, `tools/floorplan/owner_marks.py`) → снова загрузка (Э1) с тем же ключом.
// Ключ владельца `o` — из адреса; сервер сверяет его на каждом запросе (без него — 404).
// С4 (T-try-S4; макет remlab-logs/try-s4-maket, поправки владельца): слева «Исходная планировка», справа «3D план» — наш план с правкой окон и
// дверей (`PlanEdit2D`); оба рисунка в одной рамке и одном масштабе (рамка панели на листе `sheet`; нет её или лист другой формы — «масштаб
// примерный»), оба открываются на весь экран; «Сохранить» — пересборка плана и 3D (`owner-opening-edit`), страница ждёт её и перерисовывает план.

import { useCallback, useEffect, useState } from "react";
import l from "@/components/trial/landing.module.css";
import c from "@/components/trial/check.module.css";
import s from "@/components/trial/plan-edit.module.css";
import { ExpandIcon, PlanEdit2D } from "@/components/trial/PlanEdit2D";
import { SheetZoom } from "@/components/trial/SheetZoom";
import { OverlayCard } from "@/components/trial/OverlayCard";
import { OwnerSteps } from "@/components/trial/StepTools";
import { UluchshenieNote } from "@/components/trial/UluchshenieNote";
import {
  floorplanResult, trialMarkRow, trialOwnerPlanView, type EtazhiBlock, type FloorplanResult, type TrialMarkRow, type TrialOwnerPanel, type TrialOwnerPlanView,
} from "@/contracts/trial";
import {
  MARK_LABEL, celostnostLines, deviationLine, effortLine, ispravlenoLines, listaLine, maybeWrong, noteText, okEditKey, ownerOpeningEditHref, ownerSheetHref, noteList, readerLine, resultLine, savedLine, scaleSentence, sizeNote,
  startHref, tourLink, verdictTone, viewer3dHref, type RoomNote,
} from "@/lib/trial/owner-check";
import type { TrialLang } from "@/lib/trial/i18n";
import { sameSheet, sheetRect, viewBox, type Box, type OpOut } from "@/lib/trial/plan-edit";

type Summary = { etazhi: EtazhiBlock | null; scale: FloorplanResult["scale"]; rooms: number; hasPlan: boolean; traceRunId: number | null; notes: RoomNote[] };
type Load = { kind: "loading" } | { kind: "denied" } | { kind: "error" } | { kind: "ok"; mark: TrialMarkRow | null; summary: Summary | null };
type Msg = { ok: boolean; text: string } | null;

/** Ответ «Сохранить» с ошибкой — словами для владельца. */
const SAVE_ERR: Record<string, string> = {
  stale: "План успел обновиться — правки не сохранились. Сделайте их ещё раз на новом плане.",
  busy: "Сейчас идёт другая пересборка. Подождите пару минут и сохраните ещё раз.",
  edit_limit: "На сегодня пересборок слишком много — попробуйте завтра.",
  bad_opening: "План успел обновиться — обновите страницу и поправьте ещё раз.",
  too_many: "Слишком много правок окон и дверей в этом задании.",
  not_ready: "План ещё не готов к правке.",
  expired: "Срок хранения задания вышел — правка недоступна.",
};
const isActive = (v: TrialOwnerPlanView | null): string | null =>
  v?.rebuild && (v.rebuild.state === "queued" || v.rebuild.state === "running") ? v.rebuild.id : null;
const reqId = (): string => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^A-Za-z0-9]/g, "").slice(0, 40);

/** Лист слева в той же рамке, что наш план справа (один масштаб); отданная картинка не того же листа — целиком, «масштаб примерный». */
function SheetPic({ src, panel, size, vb, onOpen, onBroken }: {
  src: string; panel: TrialOwnerPanel | null; size: TrialOwnerPlanView["sheetSize"]; vb: Box | null; onOpen: () => void; onBroken: () => void;
}) {
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const aligned = !!(nat && panel?.sheet && size && vb && sameSheet(nat, size));
  if (aligned && panel?.sheet && size && vb) {
    const r = sheetRect(panel.sheet, size);
    return (
      <button type="button" className={s.pic} onClick={onOpen} aria-label="Открыть лист на весь экран" data-testid="check-sheet-open">
        <svg viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`} role="img" aria-label="Лист, который вы загрузили" data-testid="check-sheet-same">
          <image href={src} x={r.x} y={r.y} width={r.w} height={r.h} preserveAspectRatio="none" />
        </svg>
        <span className={c.expand} aria-hidden="true"><ExpandIcon /></span>
      </button>
    );
  }
  return (
    <>
      <button type="button" className={c.sheet} onClick={onOpen} aria-label="Открыть лист на весь экран" data-testid="check-sheet-open">
        {/* eslint-disable-next-line @next/next/no-img-element -- лист задания: свой адрес по ключу владельца, оптимизатор не нужен */}
        <img src={src} alt="Лист, который вы загрузили" onError={onBroken} data-testid="check-sheet"
          onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
        <span className={c.expand} aria-hidden="true"><ExpandIcon /></span>
      </button>
      {panel && nat ? <p className={s.approx} data-testid="check-sheet-approx">Масштаб примерный: лист показан целиком.</p> : null}
    </>
  );
}

export function OwnerCheck({ id, o, k, lang = "ru" }: { id: string; o: string; k: string | null; lang?: TrialLang }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sheetOk, setSheetOk] = useState(true);
  const [zoom, setZoom] = useState(false);
  const [origin, setOrigin] = useState("");
  const [view, setView] = useState<TrialOwnerPlanView | null>(null);
  const [pi, setPi] = useState(0);
  const [wait, setWait] = useState<string | null>(null);
  const [gen, setGen] = useState(0);
  const [msg, setMsg] = useState<Msg>(null);
  const url = `/api/trial/${encodeURIComponent(id)}/mark?o=${encodeURIComponent(o)}`;
  const sheet = ownerSheetHref(id, o);
  const editUrl = ownerOpeningEditHref(id, encodeURIComponent(o));

  /** Что рисовать на «3D план» (С4); нет плана для правки (прежний путь, не готово) — null: справа как было. */
  const fetchView = useCallback(async (): Promise<TrialOwnerPlanView | null> => {
    try {
      const res = await fetch(editUrl, { cache: "no-store" });
      if (!res.ok) return null;
      const v = trialOwnerPlanView.safeParse(await res.json());
      return v.success ? v.data : null;
    } catch { return null; }
  }, [editUrl]);
  useEffect(() => { void fetchView().then(setView); }, [fetchView]);

  // ждём пересборку (свою или уже идущую при открытии) — опрос раз в 4 с; готово — новый план, не вышло — правки остаются
  const pending = wait ?? isActive(view);
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(() => void fetchView().then((v) => {
      if (!v) return;
      setView(v);
      if (v.rebuild?.id !== pending || isActive(v)) return;
      setWait(null);
      if (v.rebuild.state === "done") setGen((g) => g + 1);   // правки легли в план — редактор заново с плана, не «Правок: N» поверх готового
      setMsg(v.rebuild.state === "done" ?{ ok: true, text: "Готово: план и 3D пересобраны с вашими правками." }
        : { ok: false, text: `Пересобрать не вышло${v.rebuild.error ? ` (${v.rebuild.error})` : ""}. Правки остались — нажмите «Сохранить» ещё раз.` });
    }), 4000);
    return () => clearInterval(t);
  }, [pending, fetchView]);

  const panel = view?.panels[pi] ?? view?.panels[0] ?? null;
  const editable = !!panel && panel.walls.length > 0 && panel.rooms.length > 0;
  const vb = editable && panel ? viewBox(panel) : null;

  const save = useCallback(async (chunks: OpOut[][]): Promise<boolean> => {
    if (!view || !panel) return false;
    setMsg(null);
    let edit: string | null = null;
    for (const ops of chunks) {
      try {
        const res = await fetch(editUrl, { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ request_id: reqId(), base_version: view.version, panel: panel.id, ops }) });
        const b = (await res.json().catch(() => ({}))) as { error?: string; edit?: { id?: string } | null };
        if (!res.ok) {
          setMsg({ ok: false, text: SAVE_ERR[b.error ?? ""] ?? "Не сохранилось — нажмите ещё раз." });
          if (b.error === "stale") void fetchView().then(setView);
          return false;
        }
        if (b.edit?.id) edit = b.edit.id;
      } catch { setMsg({ ok: false, text: "Не сохранилось — проверьте связь и нажмите ещё раз." }); return false; }
    }
    if (!edit) { setMsg({ ok: true, text: "Ничего не изменилось — план прежний." }); return false; }
    setWait(edit);
    return true;
  }, [view, panel, editUrl, fetchView]);

  useEffect(() => {
    setOrigin(window.location.origin);
    let alive = true;
    void (async () => {
      try {
        const res = await fetch(url, { cache: "no-store" });
        if (res.status === 404) return alive && setLoad({ kind: "denied" });
        if (!res.ok) throw new Error(String(res.status));
        const b = (await res.json()) as { mark?: unknown; summary?: { etazhi?: unknown; scale?: unknown; rooms?: number; hasPlan?: unknown; traceRunId?: unknown; notes?: unknown } | null };
        const r = b.summary ? floorplanResult.shape.scale.safeParse(b.summary.scale) : null;
        const summary: Summary | null = b.summary && r?.success ? {
          etazhi: (b.summary.etazhi as EtazhiBlock | null) ?? null, scale: r.data, rooms: Number(b.summary.rooms ?? 0),
          hasPlan: b.summary.hasPlan === true, traceRunId: Number.isInteger(b.summary.traceRunId) && (b.summary.traceRunId as number) > 0 ? (b.summary.traceRunId as number) : null,
          notes: noteList(b.summary.notes),            // пометки собрал сервер (`resultRoomNotes`); чужая форма — отброшена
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
  const dev = summary ? deviationLine(summary.scale, lang) : null;
  return (
    <div className={c.wrapCheck} data-testid="owner-check">
      <h1 className={c.srOnly}>Итог проверки листа</h1>
      {e ? (
        <div className={c.verdict} data-tone={verdictTone(e.verdict)} data-testid="check-verdict">
          <p className={c.verdictHead}>{resultLine(e, summary?.traceRunId ?? null)}</p>
          {e.verdictText ? <p className={c.verdictText}>{e.verdictText}</p> : null}
          {e.rules.length ? <ul className={c.rules}>{e.rules.map((r: EtazhiBlock["rules"][number]) => <li key={r.code}><b>{r.code}</b> — {r.text}</li>)}</ul> : null}
          <p className={c.meta} data-testid="check-reader">{readerLine(e)}</p>
          {e.effort ? <p className={c.meta} data-testid="check-effort">{effortLine(e, lang)}</p> : null}
          {e.lista ? <p className={c.meta} data-testid="check-lista">{listaLine(e, lang)}</p> : null}
          {ispravlenoLines(e, lang).map((t, i) => <p key={i} className={c.meta} data-testid="check-ispravleno">{t}</p>)}
          {celostnostLines(e, lang).map((t, i) => <p key={i} className={c.meta} data-testid="check-celostnost">{t}</p>)}
          <UluchshenieNote id={id} o={o} e={e} />
          <OwnerSteps id={id} o={o} only={["labels", "reader"]} />
        </div>
      ) : <p className={`${l.card} ${c.box} ${c.legacy}`}>{summary ? "Это задание прочитано прежним путём — строки итога нет." : "Результата ещё нет: задание не готово."}</p>}

      {editable && view && view.panels.length > 1 ? (
        <div className={s.tabs} role="group" aria-label="Этажи">
          {view.panels.map((p, i) => (
            <button key={p.id} type="button" className={s.chip} aria-pressed={p.id === panel?.id}
              disabled={!!pending} onClick={() => setPi(i)}>{p.title || `План ${i + 1}`}</button>
          ))}
        </div>
      ) : null}
      <div className={c.pair}>
        <div className={`${l.card} ${c.box}`}>
          <h2 className={c.colHead}>Исходная планировка</h2>
          {sheetOk ? <SheetPic src={sheet} panel={editable ? panel : null} size={view?.sheetSize ?? null} vb={vb} onOpen={() => setZoom(true)}
            onBroken={() => setSheetOk(false)} />
            : <p className={c.cap}>Лист не показывается как картинка (файл снят по сроку или это PDF без превью).</p>}
        </div>

        <div className={`${l.card} ${c.box}`} data-testid="check-plan-card">
          {editable && panel && vb ? (
            <PlanEdit2D key={`${view?.version}-${panel.id}-${gen}`} panel={panel} vb={vb} busy={!!pending} onSave={save}
              head={<h2 className={c.colHead}>3D план</h2>} />
          ) : <h2 className={c.colHead}>3D план</h2>}
          {msg ? <p className={msg.ok ? s.done : s.err} role={msg.ok ? "status" : "alert"} data-testid="plan-msg">{msg.text}</p> : null}
          <div className={editable ? s.more : c.answer}>
            {summary?.hasPlan && origin ? (
              <>
                {editable ? null : <p>Наш план квартиры в объёме: вид сверху и прогулка внутри.</p>}
                <a className={`${l.btn} ${l.btnPrimary}`} href={viewer3dHref(origin, id, o, "ru", view?.version)} target="_blank" rel="noopener noreferrer"
                  data-testid="check-3d">Посмотреть в 3D</a>
                {/* план, не пропущенный проверкой, не скрываем — с пометкой словами сторожа (владелец TG 2037) */}
                {e && maybeWrong(e) ? <p className={c.maybe} data-testid="check-3d-maybe">{maybeWrong(e)}</p> : null}
              </>
            ) : null}
            {editable ? null : <p>Тур и вкладка «План квартиры» — лист рядом с построенным: сверьте комнаты и двери.</p>}
            {okEditKey(k) ? <a className={`${l.btn} ${summary?.hasPlan ? l.btnSecondary : l.btnPrimary}`} href={tourLink(id, k)} data-testid="check-tour">Открыть тур</a>
              : editable ? null : <p className={c.cap}>Ссылка в тур — по ключу правки.</p>}
          </div>
          {dev ? <p className={c.dev} data-testid="check-deviation">{dev}</p> : null}
          {sc?.ok ? <p className={c.scale} data-ok="1" data-testid="check-scale">{sc.text}</p> : null}
          {note ? <p className={c.note} data-testid="check-size-note"><i aria-hidden="true">!</i><span>{note}</span></p>
            : sc && !sc.ok ? <p className={c.scale} data-ok="0" data-testid="check-scale">{sc.text}</p> : null}
          {/* правки человека у комнат (совет 107 § 1): серая — по его цифрам, жёлтая — не уложилась / не сходится с листом. «Поправить» нет:
              таблица Э2 закрыта после «Далее», редактор плана ещё не влит */}
          {summary?.notes.length ? (
            <ul className={c.roomNotes} data-testid="check-room-notes">
              {summary.notes.map((n, i) => (
                <li key={`${n.id}-${i}`} data-tone={n.tone} data-testid="check-room-note">{n.name ? <><b>{n.name}</b> — </> : null}{noteText(n, lang)}</li>
              ))}
            </ul>
          ) : null}
          {summary ? <p className={c.cap}>Комнат в ответе: {summary.rooms}. Мебели в этой пробе нет — только стены и комнаты.</p> : null}
        </div>
      </div>

      {editable && panel && vb ? <OverlayCard src={sheet} panel={panel} size={view?.sheetSize ?? null} vb={vb} markUrl={url} /> : null}

      <div className={`${l.card} ${c.box} ${c.mark}`}>
        <h2>{MARK_LABEL.learn}</h2>
        <textarea value={comment} maxLength={2000} onChange={(ev) => setComment(ev.target.value)} aria-label="Общий комментарий"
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
