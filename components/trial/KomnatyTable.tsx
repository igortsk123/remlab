"use client";

// Экран Э2 «таблица комнат» (план try-skvoznoy-02, С1; образец владельца TG 1965): что нашли на плане — Комната · Длина · Ширина · Площадь,
// жёлтое — «проверьте» с причиной, общая площадь жёлтая всегда, переспросы строкой под таблицей. Слова таблицы приходят с документом
// (`tools/floorplan/komnaty_tablica.py:ekran`), страница только рисует. «Далее» можно нажать, ничего не меняя; правки руками уходят журналом
// «было → стало» (`POST /api/trial/<id>/komnaty`, ключ `k` из ссылки). Без «Далее» план не строится — задание ждёт (TG 1961).
// С3: плашка улучшателя плохого фото — только по ссылке владельца (`?o=`), сама ходит за состоянием (`UluchshatelModal.tsx`).

import { useRef, useState, type FormEvent } from "react";
import { newRequestId } from "@/components/trial/SizesBox";
import { UluchshatelBanner } from "@/components/trial/UluchshatelModal";
import k from "@/components/trial/komnaty.module.css";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import type { TrialKomnatyDoc } from "@/contracts/trial";
import { textOf, type TrialLang, type TrialText } from "@/lib/trial/i18n";
import { buildPravki, cellKey, initialValues, showNum, type CellKey, type Pole, type Values } from "@/lib/trial/komnaty-form";
import { sajtLine } from "@/lib/trial/komnaty-sajt";

type Words = TrialText["komnaty"];
type Cell = TrialKomnatyDoc["total"]["cell"];

function errorOf(status: number, t: Words): string {
  return status === 403 ? t.forbidden : status === 409 ? t.gone : t.error;
}

function Input({ id, cell, value, changed, unit, label, bad, t, onChange }: {
  id: CellKey; cell: Cell; value: string; changed: boolean; unit: string; label: string; bad: boolean; t: Words; onChange: (v: string) => void;
}) {
  return (
    <div className={k.field} data-yellow={cell.yellow ? "1" : undefined} data-changed={changed ? "1" : undefined}>
      <input id={`km-${id}`} inputMode="decimal" autoComplete="off" value={value} placeholder="—" aria-label={label}
        aria-invalid={bad || undefined} title={changed ? t.changed : cell.why ?? undefined} onChange={(e) => onChange(e.target.value)} />
      <span aria-hidden="true">{unit}</span>
    </div>
  );
}

/** Жёлтые пометки строки — одной строкой под ней: «Длина: на плане 3,4 — проверьте». */
function Whys({ items, span }: { items: [string, Cell][]; span: number }) {
  const ys = items.filter(([, c]) => c.yellow && c.why);
  if (!ys.length) return null;
  return (
    <tr className={k.whyRow}>
      <td colSpan={span}>{ys.map(([col, c]) => <span key={col}>{items.length > 1 ? `${col}: ` : ""}{c.why}</span>)}</td>
    </tr>
  );
}

type Props = { id: string; k: string; lang: TrialLang; doc: TrialKomnatyDoc; onDone?: () => void };

export function KomnatyTable({ id, k: key, lang, doc, onDone }: Props) {
  const t = textOf(lang).komnaty;
  const [init] = useState<Values>(() => initialValues(doc, lang));
  const [values, setValues] = useState<Values>(init);
  const times = useRef<Record<string, string>>({});
  const rid = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [bad, setBad] = useState<CellKey | null>(null);
  const cols = doc.cols.length === 4 ? doc.cols : ["", "", "", ""];
  const unit = (p: Pole) => (p === "ploshchad" ? t.m2 : t.m);
  const set = (c: CellKey) => (v: string) => {
    setValues((x) => ({ ...x, [c]: v }));
    times.current[c] = new Date().toISOString();
    rid.current = null; setErr(null); setBad(null);
  };
  const input = (c: CellKey, cell: Cell, p: Pole, label: string) =>
    <Input id={c} cell={cell} value={values[c] ?? ""} changed={(values[c] ?? "").trim() !== (init[c] ?? "")} unit={unit(p)} label={label}
      bad={bad === c} t={t} onChange={set(c)} />;

  async function send(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const b = buildPravki(doc, values, times.current);
    if (!b.ok) { setBad(b.bad); setErr(t.badNumber); document.getElementById(`km-${b.bad}`)?.focus(); return; }
    rid.current ??= newRequestId();
    setBusy(true); setErr(null);
    try {
      const res = await fetch(`/api/trial/${encodeURIComponent(id)}/komnaty`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ k: key, request_id: rid.current, pravki: b.pravki }),
      });
      if (res.ok) { onDone?.(); return; }
      setErr(errorOf(res.status, t));
    } catch {
      setErr(t.error);
    } finally {
      setBusy(false);
    }
  }

  const [lead, ...more] = doc.title;
  const sajt = sajtLine(doc.sajt, lang);
  return (
    <form className={`${l.card} ${s.askCard}`} data-testid="trial-komnaty" onSubmit={(e) => void send(e)} noValidate>
      <h1 className={s.askTitle}>{lead}</h1>
      {more.map((p) => <p key={p} className={s.askLead}>{p}</p>)}
      <UluchshatelBanner id={id} lang={lang} />
      {doc.note ? <p className={k.note} role="note">{doc.note}</p> : null}
      {doc.empty ? <p className={k.note} role="note">{doc.empty}</p> : null}
      <table className={k.table}>
        <thead><tr>{cols.map((c, i) => <th key={i} scope="col">{c}</th>)}</tr></thead>
        <tbody>
          {doc.rows.map((r) => [
            <tr key={r.n} data-testid="komnaty-row">
              <th scope="row">{r.name}{r.outside ? <small>{t.outside}</small> : null}</th>
              {(["dlina", "shirina", "ploshchad"] as const).map((p, i) => <td key={p}>{input(cellKey(r.n, p), r.cells[p], p, `${r.name}: ${cols[i + 1]}`)}</td>)}
            </tr>,
            <Whys key={`${r.n}-why`} span={4} items={[[cols[1]!, r.cells.dlina], [cols[2]!, r.cells.shirina], [cols[3]!, r.cells.ploshchad]]} />,
          ])}
          <tr className={k.total}>
            <th scope="row" colSpan={3}>{doc.total.name}{doc.total.living ? <small>{t.living} {showNum(doc.total.living, lang)} {t.m2}</small> : null}</th>
            <td>{input("obshchaya:ploshchad", doc.total.cell, "ploshchad", doc.total.name)}</td>
          </tr>
          <Whys span={4} items={[[doc.total.name, doc.total.cell]]} />
        </tbody>
      </table>
      {sajt ? (
        <p className={k.sajt} data-testid="komnaty-sajt">
          {sajt}{doc.sajt?.url ? <> — <a href={doc.sajt.url} target="_blank" rel="noopener noreferrer nofollow">{t.sajtLink}</a></> : null}
        </p>
      ) : null}
      {doc.asks.length ? (
        <div className={k.asks}><b>{t.asksTitle}</b><ul>{doc.asks.map((a) => <li key={a}>{a}</li>)}</ul></div>
      ) : null}
      {err ? <p className={s.sizesErr} role="alert">{err}</p> : null}
      <div className={s.askActions}>
        <button className={`${l.btn} ${l.btnPrimary}`} type="submit" disabled={busy} data-testid="komnaty-next">{busy ? t.sending : t.next}</button>
      </div>
    </form>
  );
}
