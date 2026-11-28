"use client";

// «Спросить площади» (план try-ploshchadi-01; макет владельца TG 3980/3985, экраны а/б/в и плашка г). Пока план читается, на странице ожидания —
// карточка вопроса: экран выбирает ВОРКЕР по ответу читателя подписей (`tools/floorplan/ask_areas.py:choose_screen`, одно место), страница лишь
// рисует `job.ask.screen`. Поля необязательные, «Пропустить» всегда видно, основное чтение человека не ждёт. Числа → `POST /api/trial/<id>/areas`
// (ключ правки `k` из ссылки; пересчёт по кэшу, без платного чтения). Сервер сомневается (сумма комнат больше общей, расхождение втрое) —
// «проверьте цифры» с подтверждением, не тревога по плану. На результате у «пропустившего» — плашка с одним полем общей площади (`AreasPlate`).

import { useRef, useState, type FormEvent } from "react";
import { newRequestId, listingNote, sendErrorText } from "@/components/trial/SizesBox";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import type { TrialJobView } from "@/contracts/trial";
import { buildAnswer, dotPos, failOf, initialValues, type AskView, type FormValues } from "@/lib/trial/areas-form";
import type { Doubt } from "@/lib/trial/areas-check";
import { textOf, type TrialLang, type TrialText } from "@/lib/trial/i18n";

type Words = TrialText["areas"];

async function post(id: string, body: Record<string, unknown>): Promise<{ ok: true } | { ok: false; status: number; j: { error?: unknown; doubt?: unknown } }> {
  try {
    const res = await fetch(`/api/trial/${encodeURIComponent(id)}/areas`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (res.ok) return { ok: true };
    return { ok: false, status: res.status, j: (await res.json().catch(() => ({}))) as { error?: unknown; doubt?: unknown } };
  } catch {
    return { ok: false, status: 0, j: { error: "network" } };
  }
}

const doubtText = (d: Doubt, t: Words) => (d.why === "sum_gt_total" ? t.verifySum : d.why === "far_from_plan" ? t.verifyFar : t.verifyTotal);

function Field({ id, label, value, onChange, placeholder, unit, invalid, aria }: {
  id: string; label?: string; value: string; onChange: (v: string) => void; placeholder: string; unit: string; invalid?: boolean; aria?: string;
}) {
  return (
    <div className={s.askField}>
      <input id={id} inputMode="decimal" autoComplete="off" value={value} placeholder={placeholder} aria-label={aria ?? label}
        aria-invalid={invalid || undefined} onChange={(e) => onChange(e.target.value)} />
      <span aria-hidden="true">{unit}</span>
    </div>
  );
}

type AskProps = { id: string; k: string; lang: TrialLang; ask: AskView; onDone?: () => void };

/** Экраны а/б/в. После ответа или «Пропустить» карточка уходит сама: опрос задания принесёт `ask.answered`. */
export function AreasAsk({ id, k, lang, ask, onDone }: AskProps) {
  const t = textOf(lang).areas;
  const [v, setV] = useState<FormValues>(() => initialValues(ask, lang));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [bad, setBad] = useState<string | null>(null);
  const [doubt, setDoubt] = useState<Doubt | null>(null);
  const rid = useRef<string | null>(null);
  const sheet = ask.sheet ? `/api/trial/${encodeURIComponent(id)}/ask-sheet` : null;
  const named = ask.screen !== "total";
  const found = ask.rooms.filter((r) => r.areaM2 !== null).length;
  const [title, lead] = ask.screen === "check" ? [t.checkTitle, t.checkLead(found, ask.rooms.length)]
    : ask.screen === "rooms" ? [t.roomsTitle, t.roomsLead] : [t.totalTitle, t.totalLead];
  const change = (f: (x: FormValues) => FormValues) => { setV(f); rid.current = null; setErr(null); setBad(null); setDoubt(null); };

  async function send(e: FormEvent | null, force = false) {
    e?.preventDefault();
    if (busy) return;
    const b = buildAnswer(ask, v);
    if (!b.ok) { setBad(b.field); setErr(b.why === "bad" ? t.badNumber : t.outOfRange); return; }
    rid.current ??= newRequestId();
    setBusy(true);
    setErr(null);
    const body = b.body === "skip" ? { k, request_id: rid.current, skip: true } : { k, request_id: rid.current, ...b.body, ...(force ? { force: true } : {}) };
    const r = await post(id, body);
    setBusy(false);
    if (r.ok) { onDone?.(); return; }
    const f = failOf(r.status, r.j);
    if (f.kind === "doubt") setDoubt(f.doubt);
    else if (f.kind === "field") setErr(t.outOfRange);
    else setErr(r.j.error === "network" ? t.error : sendErrorText(r.j.error, textOf(lang).sizes));
  }

  async function skip() {
    if (busy) return;
    setBusy(true);
    setErr(null);
    const r = await post(id, { k, request_id: newRequestId(), skip: true });
    setBusy(false);
    if (r.ok) onDone?.(); else setErr(t.error);
  }

  const form = (
    <form onSubmit={(e) => void send(e)} data-testid="trial-areas" noValidate>
      {named ? (
        <div className={s.askRooms}>
          {ask.rooms.map((r) => (
            <div className={s.askRow} key={r.n}>
              <span className={s.askNum} aria-hidden="true">{r.n}</span>
              <label htmlFor={`ar-${r.n}`}>{r.name}{r.areaM2 !== null ? <span className={s.askFound}>{t.fromPlan}</span> : null}</label>
              <Field id={`ar-${r.n}`} aria={`${r.n}. ${r.name}`} value={v.rooms[r.n] ?? ""} placeholder={t.placeholder} unit={t.unit}
                invalid={bad === `room:${r.n}` || !!doubt?.rooms.includes(r.n)} onChange={(x) => change((p) => ({ ...p, rooms: { ...p.rooms, [r.n]: x } }))} />
            </div>
          ))}
        </div>
      ) : null}
      {named ? (
        <div className={s.askTotal}>
          <label htmlFor="ar-total">{t.totalLabel}<small>{t.totalHint}</small></label>
          <Field id="ar-total" value={v.total} placeholder={t.placeholder} unit={t.unit} invalid={bad === "total" || doubt?.why === "total_far_from_rooms"}
            onChange={(x) => change((p) => ({ ...p, total: x }))} />
        </div>
      ) : (
        <div className={s.askSingle}>
          <label htmlFor="ar-total">{t.totalField}</label>
          <Field id="ar-total" value={v.total} placeholder={t.totalPlaceholder} unit={t.unit} invalid={bad === "total"} onChange={(x) => change((p) => ({ ...p, total: x }))} />
        </div>
      )}
      {err ? <p className={s.sizesErr} role="alert">{err}</p> : null}
      {doubt ? (
        <div className={s.warn} role="alert" data-testid="trial-areas-verify"><b>{t.verifyTitle}</b>{doubtText(doubt, t)}</div>
      ) : null}
      <div className={s.askActions}>
        {doubt ? (
          <button className={`${l.btn} ${l.btnPrimary}`} type="button" disabled={busy} onClick={() => void send(null, true)}>{busy ? t.sending : t.verifyConfirm}</button>
        ) : (
          <button className={`${l.btn} ${l.btnPrimary}`} type="submit" disabled={busy}>{busy ? t.sending : t.next}</button>
        )}
        <button className={`${l.btn} ${l.btnSecondary}`} type="button" disabled={busy} onClick={() => void skip()}>{t.skip}</button>
      </div>
      <p className={s.askNote}>{named ? t.noteRooms : t.noteTotal}</p>
    </form>
  );

  return (
    <div className={`${l.card} ${s.askCard}`} data-testid={`trial-ask-${ask.screen}`}>
      <div className={s.askGrid}>
        <div>
          <span className={s.askPill}>{t.pill}</span>
          <h1 className={s.askTitle}>{title}</h1>
          <p className={s.askLead}>{lead}</p>
          {sheet ? (
            <div className={s.askSheet}>
              {/* eslint-disable-next-line @next/next/no-img-element -- лист задания: свой адрес, оптимизатор картинок не нужен */}
              <img src={sheet} alt={t.plan} />
              {named ? ask.rooms.map((r) => <span key={r.n} className={s.askDot} style={dotPos(r)}>{r.n}</span>) : null}
            </div>
          ) : null}
          {sheet && named ? <p className={s.askCap}>{t.cap}</p> : null}
        </div>
        {form}
      </div>
    </div>
  );
}

type PlateProps = { id: string; k: string; lang: TrialLang; job: TrialJobView; onSent?: () => void };

/** Плашка г: на результате нет площадей и человек их не указал — одно поле общей площади и «Уточнить». Ход пересчёта — из опроса (`job.listing`). */
export function AreasPlate({ id, k, lang, job, onSent }: PlateProps) {
  const t = textOf(lang).areas;
  const [val, setVal] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [doubt, setDoubt] = useState<Doubt | null>(null);
  const rid = useRef<string | null>(null);
  const note = listingNote(job, sent, textOf(lang).sizes);

  async function send(e: FormEvent | null, force = false) {
    e?.preventDefault();
    if (busy) return;
    const b = buildAnswer({ rooms: [] }, { total: val, rooms: {} });
    if (!b.ok) { setErr(b.why === "bad" ? t.badNumber : t.outOfRange); return; }
    if (b.body === "skip") return;
    rid.current ??= newRequestId();
    setBusy(true);
    setErr(null);
    const r = await post(id, { k, request_id: rid.current, ...b.body, ...(force ? { force: true } : {}) });
    setBusy(false);
    if (r.ok) { setSent(true); onSent?.(); return; }
    const f = failOf(r.status, r.j);
    if (f.kind === "doubt") setDoubt(f.doubt);
    else if (f.kind === "field") setErr(t.outOfRange);
    else setErr(r.j.error === "network" ? t.error : sendErrorText(r.j.error, textOf(lang).sizes));
  }

  return (
    <div className={s.warn} data-testid="trial-areas-plate">
      <b>{t.plateTitle}</b>
      {t.plateText}
      <form className={s.askFix} onSubmit={(e) => void send(e)} noValidate>
        <Field id="ap-total" aria={t.plateField} value={val} placeholder={t.platePlaceholder} unit={t.unit} invalid={!!err}
          onChange={(x) => { setVal(x); rid.current = null; setErr(null); setDoubt(null); }} />
        {doubt ? (
          <button className={`${l.btn} ${l.btnPrimary}`} type="button" disabled={busy} onClick={() => void send(null, true)}>{t.verifyConfirm}</button>
        ) : (
          <button className={`${l.btn} ${l.btnSecondary}`} type="submit" disabled={busy || job.listing === "applying" || !val.trim()}>{busy ? t.sending : t.plateSend}</button>
        )}
      </form>
      {doubt ? <p className={s.sizesErr} role="alert"><b>{t.verifyTitle}</b> {doubtText(doubt, t)}</p> : null}
      {err ? <p className={s.sizesErr} role="alert">{err}</p> : null}
      {!err && note ? <p className={note.bad ? s.sizesErr : s.sizesOk} role="status" data-testid="trial-areas-state">{note.text}</p> : null}
    </div>
  );
}
