"use client";

// Экран Э2 «таблица комнат» (план try-skvoznoy-02, С1; образец владельца TG 1965): что нашли на плане — Комната · Длина · Ширина · Площадь,
// жёлтое — «проверьте» с причиной, общая площадь жёлтая всегда, переспросы строкой под таблицей. Слова таблицы приходят с документом
// (`tools/floorplan/komnaty_tablica.py:ekran`), страница только рисует. «Далее» можно нажать, ничего не меняя; правки руками уходят журналом
// «было → стало» (`POST /api/trial/<id>/komnaty`, ключ `k` из ссылки). Без «Далее» план не строится — задание ждёт (TG 1961).
// С3: плашка улучшателя плохого фото — только по ссылке владельца (`?o=`), сама ходит за состоянием (`UluchshatelModal.tsx`).

import { useEffect, useRef, useState, type FormEvent } from "react";
import { newRequestId } from "@/components/trial/SizesBox";
import { OwnerSteps } from "@/components/trial/StepTools";
import { UluchshatelBanner } from "@/components/trial/UluchshatelModal";
import k from "@/components/trial/komnaty.module.css";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import { KOMNATY_COMMENT_MAX, type TrialKomnatyDoc } from "@/contracts/trial";
import { textOf, type TrialLang, type TrialText } from "@/lib/trial/i18n";
import { buildPravki, cellKey, initialValues, showNum, whyItems, type CellKey, type Pole, type Values } from "@/lib/trial/komnaty-form";
import { docOfKvartira, kvartiryOf } from "@/lib/trial/komnaty-kvartiry";
import { sajtLine } from "@/lib/trial/komnaty-sajt";

type Words = TrialText["komnaty"];
type Cell = TrialKomnatyDoc["total"]["cell"];

function errorOf(status: number, t: Words): string {
  return status === 403 ? t.forbidden : status === 409 ? t.gone : t.error;
}

function Input({ id, cell, value, changed, unit, label, bad, sverka, t, onChange }: {
  id: CellKey; cell: Cell; value: string; changed: boolean; unit: string; label: string; bad: boolean; sverka: boolean; t: Words; onChange: (v: string) => void;
}) {
  return (
    <div className={k.field} data-yellow={cell.yellow ? "1" : undefined} data-changed={changed ? "1" : undefined}
      data-sverka={sverka && !cell.yellow && cell.src === "plan" ? "1" : undefined}>
      <input id={`km-${id}`} inputMode="decimal" autoComplete="off" value={value} placeholder="—" aria-label={label}
        aria-invalid={bad || undefined} title={changed ? t.changed : cell.why ?? undefined} onChange={(e) => onChange(e.target.value)} />
      <span aria-hidden="true">{unit}</span>
    </div>
  );
}

/** Жёлтые пометки строки — одной строкой под ней: «Длина: на плане 3,4 — проверьте». Одна причина у нескольких клеток («длина × ширина ≠
 *  площади» красит всю строку, TG 2352) — один раз и без столбца. */
function Whys({ items, span }: { items: [string, Cell][]; span: number }) {
  const ys = whyItems(items);
  if (!ys.length) return null;
  return (
    <tr className={k.whyRow}>
      <td colSpan={span}>{ys.map((w) => <span key={w}>{w}</span>)}</td>
    </tr>
  );
}

/** `apt` — выбранная квартира (несколько на листе), её хранит страница (`TrialStatus`): тот же выбор у кружков листа (`KomnatyList`); `onApt` — нажата кнопка. */
type Props = { id: string; k: string; lang: TrialLang; doc: TrialKomnatyDoc; apt: number | null; onApt: (a: number) => void; onDone?: () => void };

/** Пометка «сверяем с листом» не висит вечно: фоновая сверка не ответила за это время — пометку прячем (таблица и так рабочая). */
const SVERKA_MAX_MS = 180_000;

function useSverka(text: string | null | undefined): string | null {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!text) return;
    const t = setTimeout(() => setLate(true), SVERKA_MAX_MS);
    return () => clearTimeout(t);
  }, [text]);
  return text && !late ? text : null;
}

/** Ключ правок квартиры: у каждой квартиры свои строки (`n` — внутри неё), правки руками не переходят между квартирами. */
const kvKey = (apt: number | null) => String(apt ?? 0);

export function KomnatyTable({ id, k: key, lang, doc, apt, onApt, onDone }: Props) {
  const t = textOf(lang).komnaty;
  const kv = kvartiryOf(doc);
  const shown = docOfKvartira(doc, apt);                // экран выбранной квартиры (несколько на листе — совет 106 § 3.4), иначе сам документ
  const kk = kvKey(apt);
  const [inits] = useState<Record<string, Values>>(() => {
    const k0 = kvartiryOf(doc);
    const apts = k0 ? k0.list.map((v) => v.apt) : [null];
    return Object.fromEntries(apts.map((a) => [kvKey(a), initialValues(docOfKvartira(doc, a), lang)]));
  });
  const init = inits[kk] ?? {};
  const [all, setAll] = useState<Record<string, Values>>(inits);
  const values = all[kk] ?? init;
  const times = useRef<Record<string, Record<string, string>>>({});
  const rid = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [bad, setBad] = useState<CellKey | null>(null);
  const cols = shown.cols.length === 4 ? shown.cols : ["", "", "", ""];
  const sverka = useSverka(doc.sverka);
  const unit =(p: Pole) => (p === "ploshchad" ? t.m2 : t.m);
  const set = (c: CellKey) => (v: string) => {
    setAll((x) => ({ ...x, [kk]: { ...(x[kk] ?? init), [c]: v } }));
    (times.current[kk] ??= {})[c] = new Date().toISOString();
    rid.current = null; setErr(null); setBad(null);
  };
  const pick = (a: number) => { onApt(a); rid.current = null; setErr(null); setBad(null); };
  // ни одна квартира не совпала с площадью объявления (директор 29.11): по умолчанию не выбрано — таблицы нет, пока человек не выберет
  const zhdyom = !!kv?.nuzhen && apt === null;
  const input = (c: CellKey, cell: Cell, p: Pole, label: string) =>
    <Input id={c} cell={cell} value={values[c] ?? ""} changed={(values[c] ?? "").trim() !== (init[c] ?? "")} unit={unit(p)} label={label}
      bad={bad === c} sverka={!!sverka} t={t} onChange={set(c)} />;

  async function send(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (zhdyom) {                                       // выбор обязателен: «Далее» без квартиры не уходит (сервер тоже ответит 422 need_kvartira)
      setErr(t.kvartiraNuzhna);
      document.querySelector<HTMLButtonElement>('[data-testid^="komnaty-kvartira-"]')?.focus();
      return;
    }
    const b = buildPravki(shown, values, times.current[kk] ?? {});
    if (!b.ok) { setBad(b.bad); setErr(t.badNumber); document.getElementById(`km-${b.bad}`)?.focus(); return; }
    rid.current ??= newRequestId();
    setBusy(true); setErr(null);
    try {
      const res = await fetch(`/api/trial/${encodeURIComponent(id)}/komnaty`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ k: key, request_id: rid.current, pravki: b.pravki,
          ...((doc.manyApts || kv) && comment.trim() ? { comment: comment.trim() } : {}), ...(kv && apt !== null ? { kvartira: apt } : {}) }),
      });
      if (res.ok) { onDone?.(); return; }
      setErr(errorOf(res.status, t));
    } catch {
      setErr(t.error);
    } finally {
      setBusy(false);
    }
  }

  const [lead, ...more] = shown.title;
  const sajt = sajtLine(doc.sajt, lang);
  return (
    <form className={`${l.card} ${s.askCard}`} data-testid="trial-komnaty" onSubmit={(e) => void send(e)} noValidate>
      <h1 className={s.askTitle}>{lead}</h1>
      {/* «проверьте цифры… или сразу „Далее“» — про таблицу; пока квартира не выбрана, таблицы нет и «Далее» не уходит */}
      {zhdyom ? null : more.map((p) => <p key={p} className={s.askLead}>{p}</p>)}
      <UluchshatelBanner id={id} lang={lang} />
      <OwnerSteps id={id} only={["labels"]} />
      {shown.note && !zhdyom ? <p className={k.note} role="note">{shown.note}</p> : null}
      {/* сверка с листом (OCR) ещё идёт — таблица рабочая, пометки «проверьте» дорисуются сами (опрос статуса); T-try-bystro-tablica */}
      <p className={sverka ? k.sverka : undefined} role="status" aria-live="polite" data-testid="komnaty-sverka" hidden={!sverka || zhdyom}>{sverka ?? ""}</p>
      {zhdyom ? null : <>
      {shown.empty ? <p className={k.note} role="note">{shown.empty}</p> : null}
      <table className={k.table} key={kk}>
        <thead><tr>{cols.map((c, i) => <th key={i} scope="col">{c}</th>)}</tr></thead>
        <tbody>
          {shown.rows.map((r) => [
            <tr key={r.n} data-testid="komnaty-row">
              <th scope="row">{r.name}{r.outside ? <small>{t.outside}</small> : null}</th>
              {(["dlina", "shirina", "ploshchad"] as const).map((p, i) => <td key={p}>{input(cellKey(r.n, p), r.cells[p], p, `${r.name}: ${cols[i + 1]}`)}</td>)}
            </tr>,
            <Whys key={`${r.n}-why`} span={4} items={[[cols[1]!, r.cells.dlina], [cols[2]!, r.cells.shirina], [cols[3]!, r.cells.ploshchad]]} />,
          ])}
          <tr className={k.total}>
            <th scope="row" colSpan={3}>{shown.total.name}{shown.total.living ? <small>{t.living} {showNum(shown.total.living, lang)} {t.m2}</small> : null}</th>
            <td>{input("obshchaya:ploshchad", shown.total.cell, "ploshchad", shown.total.name)}</td>
          </tr>
          <Whys span={4} items={[[shown.total.name, shown.total.cell]]} />
        </tbody>
      </table>
      </>}
      {/* площадь из объявления видна и до выбора квартиры — по ней человек и узнаёт свою */}
      {sajt ? (
        <p className={k.sajt} data-testid="komnaty-sajt">
          {sajt}{doc.sajt?.url ? <> — <a href={doc.sajt.url} target="_blank" rel="noopener noreferrer nofollow">{t.sajtLink}</a></> : null}
        </p>
      ) : null}
      {shown.asks.length && !zhdyom ? (
        <div className={k.asks}><b>{t.asksTitle}</b><ul>{shown.asks.map((a) => <li key={a}>{a}</li>)}</ul></div>
      ) : null}
      {/* на листе несколько целых квартир, выделенной нет (98б § 5 п.2): просьба и поле комментария — он дословно уходит в приписку Opus; «Далее» не блокируем.
          2–4 квартиры с таблицей каждой (совет 106 § 3.4) — переключатель: таблица выше сразу показывает выбранную, «Далее» строит её.
          Ни одна не совпала с площадью объявления (директор 29.11) — по умолчанию не выбрано, таблица появится после выбора, без выбора «Далее» не уходит */}
      {doc.manyApts || kv ? (
        <div className={k.many} data-testid="komnaty-many">
          <p role="note" data-testid="komnaty-many-text">{kv?.nuzhen ? t.manyAptsNikakaya : kv ? t.manyAptsVybor(kv.list.length) : t.manyApts}</p>
          {kv ? (
            <div className={k.kvartiry} role="group" aria-label={t.kvartiryLabel} data-testid="komnaty-kvartiry">
              {kv.list.map((v) => (
                <button key={v.apt} type="button" className={k.kvartira} aria-pressed={v.apt === apt} onClick={() => pick(v.apt)}
                  data-testid={`komnaty-kvartira-${v.apt}`}>
                  {t.kvartiraN(v.apt)}{v.summa != null ? <small>{showNum(v.summa, lang)} {t.m2}</small> : null}
                </button>
              ))}
            </div>
          ) : null}
          <textarea rows={2} maxLength={KOMNATY_COMMENT_MAX} value={comment} aria-label={t.manyAptsLabel} placeholder={t.manyAptsPlaceholder}
            onChange={(e) => { setComment(e.target.value); rid.current = null; setErr(null); }} data-testid="komnaty-many-comment" />
        </div>
      ) : null}
      {err ? <p className={s.sizesErr} role="alert">{err}</p> : null}
      <div className={s.askActions}>
        <button className={`${l.btn} ${l.btnPrimary}`} type="submit" disabled={busy} data-testid="komnaty-next">{busy ? t.sending : t.next}</button>
      </div>
    </form>
  );
}
