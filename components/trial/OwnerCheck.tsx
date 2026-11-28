"use client";

// Страница проверки владельца `/try/<id>/check?o=…` (T-try-etazhi-1, ADR-0498; владелец TG 4214/4216/4233): строка итога (чем прочитано, снимок кода, что сказал
// сторож — бытовыми словами), лист человека, масштаб, ссылка в тур и две кнопки «Можно строить» / «Нужна правка» с комментарием. Отметка идёт в таблицу и оттуда —
// в журнал владельца (`tools/floorplan/owner_marks.py`). Ключ владельца `o` — из адреса; сервер сверяет его на каждом запросе (без него — 404).

import { useCallback, useEffect, useState } from "react";
import l from "@/components/trial/landing.module.css";
import c from "@/components/trial/check.module.css";
import { floorplanResult, trialMarkRow, type EtazhiBlock, type FloorplanResult, type TrialMarkRow } from "@/contracts/trial";
import { MARK_LABEL, okEditKey, readerLine, savedLine, scaleSentence, sheetFileHref, sheetImageHref, tourLink, verdictTone } from "@/lib/trial/owner-check";

type Summary = { etazhi: EtazhiBlock | null; scale: FloorplanResult["scale"]; rooms: number };
type Load = { kind: "loading" } | { kind: "denied" } | { kind: "error" } | { kind: "ok"; mark: TrialMarkRow | null; summary: Summary | null };

const HEAD: Record<EtazhiBlock["verdict"], string> = {
  ready: "Проверено: ответ сошёлся с листом",
  partial: "Проверено частично",
  fix: "На правку: ответ расходится с листом",
  refused: "Лист не прочитан",
};

export function OwnerCheck({ id, o, k }: { id: string; o: string; k: string | null }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<TrialMarkRow | null>(null);
  const [sheetTry, setSheetTry] = useState(0);
  const url = `/api/trial/${encodeURIComponent(id)}/mark?o=${encodeURIComponent(o)}`;

  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const res = await fetch(url, { cache: "no-store" });
        if (res.status === 404) return alive && setLoad({ kind: "denied" });
        if (!res.ok) throw new Error(String(res.status));
        const b = (await res.json()) as { mark?: unknown; summary?: { etazhi?: unknown; scale?: unknown; rooms?: number } | null };
        const r = b.summary ? floorplanResult.shape.scale.safeParse(b.summary.scale) : null;
        const summary: Summary | null = b.summary && r?.success
          ? { etazhi: (b.summary.etazhi as EtazhiBlock | null) ?? null, scale: r.data, rooms: Number(b.summary.rooms ?? 0) } : null;
        const mark = b.mark ? trialMarkRow.parse(b.mark) : null;
        if (alive) { setLoad({ kind: "ok", mark, summary }); setSaved(mark); }
      } catch { if (alive) setLoad({ kind: "error" }); }
    })();
    return () => { alive = false; };
  }, [url]);

  const send = useCallback(async (mark: "build" | "fix") => {
    setBusy(true); setErr(null);
    try {
      const res = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ mark, comment }) });
      if (!res.ok) throw new Error(String(res.status));
      const b = (await res.json()) as { mark?: unknown };
      setSaved(trialMarkRow.parse(b.mark));
      setComment("");
    } catch { setErr("Не сохранилось — нажмите ещё раз."); } finally { setBusy(false); }
  }, [url, comment]);

  if (load.kind === "loading") return <div className={c.wrapCheck}><p role="status">Загружаю…</p></div>;
  if (load.kind === "denied") return <div className={c.wrapCheck}><p role="alert" className={c.legacy}>Такой страницы нет.</p></div>;
  if (load.kind === "error") return <div className={c.wrapCheck}><p role="alert" className={c.err}>Не загрузилось. Обновите страницу.</p></div>;

  const { summary } = load;
  const e = summary?.etazhi ?? null;
  const sc = summary ? scaleSentence(summary.scale) : null;
  return (
    <div className={c.wrapCheck} data-testid="owner-check">
      <div>
        <span className={l.eyebrow}>Проверка владельца</span>
        <h1 className={c.title}>Прочитан ли лист правильно?</h1>
        {e ? <p className={c.meta} data-testid="check-reader">{readerLine(e)}</p> : null}
      </div>

      <div className={`${l.card} ${c.box}`}>
        {e ? (
          <div className={c.verdict} data-tone={verdictTone(e.verdict)} data-testid="check-verdict">
            <p className={c.verdictHead}>{HEAD[e.verdict]}</p>
            {e.verdictText ? <p style={{ margin: "6px 0 0" }}>{e.verdictText}</p> : null}
            {e.rules.length ? <ul className={c.rules}>{e.rules.map((r: EtazhiBlock["rules"][number]) => <li key={r.code}><b>{r.code}</b> — {r.text}</li>)}</ul> : null}
          </div>
        ) : <p className={c.legacy}>{summary ? "Это задание прочитано прежним путём — строки итога нет." : "Результата ещё нет: задание не готово."}</p>}
        {sc ? <p className={c.scale} data-ok={sc.ok ? "1" : "0"} data-testid="check-scale">{sc.text}</p> : null}
        {summary ? <p className={c.cap}>Комнат в ответе: {summary.rooms}. Мебели в этой пробе нет — только стены и комнаты.</p> : null}
      </div>

      <div className={`${l.card} ${c.box} ${c.pair}`}>
        <div className={c.col}>
          <h2>Лист, который загрузил человек</h2>
          {okEditKey(k) ? (
            <div className={c.sheet}>
              {/* превью листа; нет превью — сам файл (картинка); нет и его — подпись. eslint: лист задания — свой адрес, оптимизатор не нужен */}
              {sheetTry < 2 ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={sheetTry === 0 ? sheetImageHref(id, k) : sheetFileHref(id, k)} alt="Загруженный лист" onError={() => setSheetTry((n) => n + 1)} data-testid="check-sheet" />
              ) : <p className={c.cap} style={{ padding: 16 }}>Лист не показывается как картинка (файл снят или это PDF) — откройте его из тура: вкладка «План квартиры».</p>}
            </div>
          ) :<p className={c.cap}>Лист виден по ссылке с ключом правки (<code>?k=</code>) — откройте страницу из ссылки задания.</p>}
        </div>
        <div className={c.col}>
          <h2>Ответ</h2>
          <div className={c.answer}>
            <p>Тур и вкладка «План квартиры» — лист рядом с построенным: сверьте комнаты и двери.</p>
            {okEditKey(k) ? <a className={`${l.btn} ${l.btnPrimary}`} href={tourLink(id, k)} data-testid="check-tour">Открыть тур</a>
              : <p className={c.cap}>Ссылка в тур — по ключу правки.</p>}
          </div>
        </div>
      </div>

      <div className={`${l.card} ${c.box} ${c.mark}`}>
        <h2>Ваше решение</h2>
        <p>Коротко напишите, что не так — запись уйдёт в журнал владельца вместе с листом и снимком кода.</p>
        <textarea value={comment} maxLength={2000} onChange={(ev) => setComment(ev.target.value)} aria-label="Комментарий" placeholder="Комментарий (необязательно)" />
        <div className={c.buttons}>
          <button className={`${l.btn} ${l.btnPrimary}`} type="button" disabled={busy} onClick={() => void send("build")} data-testid="mark-build">{MARK_LABEL.build}</button>
          <button className={`${l.btn} ${l.btnSecondary}`} type="button" disabled={busy} onClick={() => void send("fix")} data-testid="mark-fix">{MARK_LABEL.fix}</button>
        </div>
        {saved ? <p className={c.saved} role="status" data-testid="mark-saved">{savedLine(saved)}</p> : null}
        {err ? <p className={c.err} role="alert">{err}</p> : null}
      </div>
    </div>
  );
}
