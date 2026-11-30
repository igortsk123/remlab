"use client";

// Служебные кнопки владельца у шагов с моделью (T-try-S3 ч.2, владелец TG 2376 «где какой промпт, где мне комментарий ставить»): у каждого шага —
// «Задание» (текст, ушедший модели, с версией и md5) и поле «Комментарий» + «Сохранить» (отметка `learn` с шагом: labels / uluchshatel / reader).
// ТОЛЬКО по ссылке владельца (ключ `o`, ADR-0418): без ключа ручка отвечает 404 — не рисуется НИЧЕГО (демо-гости и покупатель служебного не видят).
// `OwnerSteps` сам ходит за заданиями Gemini (`labels`) и Opus (`reader`); улучшатель на Э4 — `UluchshenieNote`: его задание (`uluchsh`, как ушло)
// из того же списка, комментарий — своя ручка `/uluchsh`.

import { useEffect, useId, useState } from "react";
import l from "@/components/trial/landing.module.css";
import c from "@/components/trial/steps.module.css";
import type { TrialZadanie } from "@/contracts/trial";
import { okOwnerKey } from "@/lib/trial/owner-check";

const COMMENT_MAX = 2000;
const apiZadaniya = (id: string, o: string) => `/api/trial/${encodeURIComponent(id)}/zadaniya?o=${encodeURIComponent(o)}`;

/** Ключ владельца из адреса страницы (`?o=`); нет или кривой — null (служебного нет). */
export function useOwnerKey(): string | null {
  const [o] = useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    const v = new URLSearchParams(window.location.search).get("o");
    return okOwnerKey(v) ? v : null;
  });
  return o;
}

/** Один шаг: заголовок, «Задание» (раскрывается), «Комментарий» + «Сохранить». `send` → true, если ушло. Не <form>: на Э2 стоит внутри формы таблицы. */
export function StepBox({ shag, title, head, text, send }: { shag: string; title: string; head: string; text: string; send: (comment: string) => Promise<boolean> }) {
  const [open, setOpen] = useState(false);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const uid = useId();
  async function save() {
    if (busy || !comment.trim()) return;
    setBusy(true); setMsg(null);
    const ok = await send(comment.trim()).catch(() => false);
    setMsg(ok ? { ok: true, text: "Сохранено" } : { ok: false, text: "Не сохранилось — повторите" });
    if (ok) setComment("");
    setBusy(false);
  }
  return (
    <div className={c.step} role="group" data-testid={`step-${shag}`} aria-label={title}>
      <div className={c.row}>
        <b className={c.title}>{title}</b>
        <button type="button" className={c.linkBtn} aria-expanded={open} onClick={() => setOpen((v) => !v)} data-testid={`step-${shag}-task`}>
          {open ? "Скрыть задание" : "Задание"}
        </button>
      </div>
      {open ? <pre className={c.task} data-testid={`step-${shag}-task-text`}>{head ? `${head}\n\n${text}` : text}</pre> : null}
      <label className={c.label} htmlFor={uid}>Комментарий</label>
      <textarea id={uid} className={c.area} rows={2} maxLength={COMMENT_MAX} value={comment} placeholder="Что не так на этом шаге?"
        onChange={(e) => { setComment(e.target.value); setMsg(null); }} data-testid={`step-${shag}-comment`} />
      <div className={c.actions}>
        {msg ? <span role={msg.ok ? "status" : "alert"} className={msg.ok ? c.ok : c.err} data-testid={`step-${shag}-msg`}>{msg.text}</span> : null}
        <button type="button" className={`${l.btn} ${l.btnPrimary}`} onClick={() => void save()} disabled={busy || !comment.trim()} data-testid={`step-${shag}-save`}>
          {busy ? "Сохраняю…" : "Сохранить"}
        </button>
      </div>
    </div>
  );
}

export const zadanieHead = (z: TrialZadanie) => `Задание — ${z.nazvanie}, модель ${z.model} · версия ${z.versiya} (md5 ${z.md5}):`;

/** Задания задания-пробы владельцу (`GET …/zadaniya?o=`); нет ключа, 404, сеть — null. `rev` — перечитать, когда он сменился (окно Э2: улучшатель
 *  дошёл до ok/fail, его задание пришло на сервер позже таблицы). */
export function useOwnerZadaniya(id: string, o: string | null, rev?: string | null): TrialZadanie[] | null {
  const [list, setList] = useState<TrialZadanie[] | null>(null);
  useEffect(() => {
    if (!o) return;
    let off = false;
    void (async () => {
      try {
        const res = await fetch(apiZadaniya(id, o), { cache: "no-store" });
        if (!res.ok) return;
        const j = (await res.json()) as { zadaniya?: TrialZadanie[] };
        if (!off && Array.isArray(j.zadaniya)) setList(j.zadaniya);
      } catch { /* сеть — служебное, молча */ }
    })();
    return () => { off = true; };
  }, [id, o, rev]);
  return o ? list : null;
}

/** Задания Gemini/Opus владельцу: `only` — какие шаги показать на этой странице. Нет ключа, 404 или заданий нет — не рисуется ничего. */
export function OwnerSteps({ id, only, o: given }: { id: string; only: TrialZadanie["shag"][]; o?: string | null }) {
  const own = useOwnerKey();
  const o = given ?? own;
  const list = useOwnerZadaniya(id, o);
  if (!o || !list) return null;
  const show = list.filter((z) => only.includes(z.shag));
  if (!show.length) return null;
  const send = (shag: TrialZadanie["shag"]) => async (comment: string) => {
    const res = await fetch(apiZadaniya(id, o), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ shag, comment }) });
    return res.ok;
  };
  return (
    <div className={c.group} data-testid="owner-steps">
      {show.map((z) => <StepBox key={z.shag} shag={z.shag} title={z.nazvanie} head={zadanieHead(z)} text={z.text} send={send(z.shag)} />)}
    </div>
  );
}
