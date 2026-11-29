"use client";

// /try С3 улучшатель на Э2 (план try-uluchshatel-01, совет 93; TG 2137): плашка над таблицей комнат и окно «исходное / улучшенное / задание /
// комментарий». ТОЛЬКО по ссылке владельца: ключ `?o=` из адреса; без ключа ручка отвечает 404 — плашки нет (демо-гости и покупатель служебного не
// видят, ADR-0418). Лист не плохой — шага не было (state null) — плашки тоже нет. Время идёт на странице от секунд сервера и обновляется раз в 5 с.
// Крупно (нажать на любую картинку) — окно на весь экран С4 (`SheetZoom.tsx`): увеличение, сдвиг, «где я».

import { useCallback, useEffect, useRef, useState } from "react";
import l from "@/components/trial/landing.module.css";
import { SheetZoom } from "@/components/trial/SheetZoom";
import { StepBox } from "@/components/trial/StepTools";
import u from "@/components/trial/uluchsh.module.css";
import { ULUCHSH_COMMENT_MAX, type TrialUluchshView } from "@/contracts/trial-uluchsh";
import type { TrialLang } from "@/lib/trial/i18n";
import { okOwnerKey } from "@/lib/trial/owner-check";
import { ULUCHSH_POLL_MS, bannerText, uluchshWords } from "@/lib/trial/uluchsh";
import { ZADANIE_MD5, ZADANIE_VERSIYA, zadanieText } from "@/lib/trial/uluchsh-zadanie";

const api = (id: string, o: string, tail = "") => `/api/trial/${encodeURIComponent(id)}/uluchsh${tail}?o=${encodeURIComponent(o)}`;

/** Состояние шага для ссылки владельца; без ключа или 404 — null (плашки нет). Пока идёт — опрос раз в 5 с, время тикает каждую секунду. */
function useUluchsh(id: string, o: string | null): [TrialUluchshView | null, number, () => void] {
  const [view, setView] = useState<TrialUluchshView | null>(null);
  const [tick, setTick] = useState(0);
  const at = useRef(Date.now());
  const load = useCallback(async () => {
    if (!o) return;
    try {
      const res = await fetch(api(id, o), { cache: "no-store" });
      if (!res.ok) return;
      const j = (await res.json()) as { uluchsh?: TrialUluchshView };
      if (j.uluchsh) { setView(j.uluchsh); at.current = Date.now(); setTick(0); }
    } catch { /* сеть — повторит опрос */ }
  }, [id, o]);
  useEffect(() => { void load(); }, [load]);
  const waiting = view?.state === "wait";
  useEffect(() => {
    if (!waiting) return;
    const p = setInterval(() => void load(), ULUCHSH_POLL_MS);
    const t = setInterval(() => setTick(Math.floor((Date.now() - at.current) / 1000)), 1000);
    return () => { clearInterval(p); clearInterval(t); };
  }, [waiting, load]);
  return [view, (view?.sec ?? 0) + tick, () => void load()];
}

export function UluchshatelBanner({ id, lang }: { id: string; lang: TrialLang }) {
  const [o] = useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    const v = new URLSearchParams(window.location.search).get("o");
    return okOwnerKey(v) ? v : null;
  });
  const [view, sec, reload] = useUluchsh(id, o);
  const [open, setOpen] = useState(false);
  const [dims, setDims] = useState<{ w: number; h: number } | null>(null);
  const canLook = view?.state === "ok" || view?.state === "fail";
  useEffect(() => {                                    // размер листа — для текста задания (`{W}×{H}`); картинку браузер кладёт в кэш для окна
    if (!o || !canLook) return;
    const img = new Image();
    img.onload = () => setDims({ w: img.naturalWidth, h: img.naturalHeight });
    img.src = `/api/trial/${encodeURIComponent(id)}/sheet?o=${encodeURIComponent(o)}`;
  }, [id, o, canLook]);
  if (!o || !view) return null;
  const text = bannerText(view.state, view.why, sec, lang);
  if (!text) return null;
  const w = uluchshWords(lang);
  const sendComment = async (comment: string) => {
    const res = await fetch(api(id, o), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ comment }) });
    return res.ok;
  };
  return (
    <>
      <div className={u.banner} role="status" data-state={view.state} data-testid="uluchsh-banner">
        <span>{text}</span>
        {canLook ? (
          <button type="button" className={u.link} onClick={() => setOpen(true)} data-testid="uluchsh-look">
            {view.state === "ok" ? w.look : w.lookFail}
          </button>
        ) : null}
      </div>
      {/* кнопки шага («Задание» / «Комментарий» / «Сохранить») — как у Gemini и Opus; результат улучшателя есть (ok / fail) — иначе кнопок нет */}
      {canLook ? <StepBox shag="uluchshatel" title="Улучшатель плохих фото" head={`Задание улучшателю — версия ${ZADANIE_VERSIYA} (md5 ${ZADANIE_MD5.slice(0, 8)}):`} text={zadanieText(dims?.w ?? null, dims?.h ?? null)} send={sendComment} /> : null}
      {open ? <UluchshatelModal id={id} o={o} lang={lang} view={view} onClose={() => { setOpen(false); reload(); }} /> : null}
    </>
  );
}

type ModalProps = { id: string; o: string; lang: TrialLang; view: TrialUluchshView; onClose: () => void };

export function UluchshatelModal({ id, o, lang, view, onClose }: ModalProps) {
  const w = uluchshWords(lang);
  const [comment, setComment] = useState(view.comment ?? "");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [dims, setDims] = useState<{ w: number; h: number } | null>(null);
  const [zoom, setZoom] = useState<string | null>(null);
  const closeZoom = useCallback(() => setZoom(null), []);
  const zoomRef = useRef<string | null>(null);
  zoomRef.current = zoom;
  const box = useRef<HTMLDivElement>(null);
  const sheet = `/api/trial/${encodeURIComponent(id)}/sheet?o=${encodeURIComponent(o)}`;
  const image = api(id, o, "/image");

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    box.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !zoomRef.current) onClose(); };   // Esc при открытом «на весь экран» закрывает только его (SheetZoom)
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("keydown", esc); prev?.focus?.(); };
  }, [onClose]);

  async function save() {
    if (busy || !comment.trim()) return;
    setBusy(true); setMsg(null);
    try {
      const res = await fetch(api(id, o), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ comment }) });
      setMsg(res.ok ? { ok: true, text: w.saved } : { ok: false, text: w.error });
    } catch {
      setMsg({ ok: false, text: w.error });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
    <div className={u.overlay} onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={box} className={u.modal} role="dialog" aria-modal="true" aria-label={w.title} tabIndex={-1} data-testid="uluchsh-modal">
        <div className={u.head}>
          <h2>{w.title}</h2>
          <button type="button" className={u.close} onClick={onClose} aria-label={w.close}>×</button>
        </div>
        {view.state === "fail" && view.why ? <p className={u.fail} role="note">{w.fail}: {w.why[view.why]} — {w.failTail}</p> : null}
        <div className={u.pair}>
          <figure>
            <figcaption>{w.source}</figcaption>
            {view.source ? (
              <button type="button" className={u.picBtn} onClick={() => setZoom(sheet)} title={w.full} aria-label={`${w.source}: ${w.full}`} data-testid="uluchsh-zoom-source">
                {/* eslint-disable-next-line @next/next/no-img-element -- служебная картинка по ключу владельца, без оптимизатора */}
                <img src={sheet} alt={w.source} onLoad={(e) => setDims({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
              </button>
            ) : <p className={u.none}>{w.noImage}</p>}
          </figure>
          <figure>
            <figcaption>{w.improved}</figcaption>
            {view.image ? (
              <button type="button" className={u.picBtn} onClick={() => setZoom(image)} title={w.full} aria-label={`${w.improved}: ${w.full}`} data-testid="uluchsh-zoom-image">
                {/* eslint-disable-next-line @next/next/no-img-element -- служебная картинка по ключу владельца, без оптимизатора */}
                <img src={image} alt={w.improved} data-testid="uluchsh-image" />
              </button>
            ) : <p className={u.none}>{w.noImage}</p>}
          </figure>
        </div>
        <details className={u.zadanie}>
          <summary>{w.zadanie} · {w.version} {ZADANIE_MD5.slice(0, 8)}</summary>
          <pre data-testid="uluchsh-zadanie">{zadanieText(dims?.w ?? null, dims?.h ?? null)}</pre>
        </details>
        {/* не <form>: окно открыто внутри формы таблицы Э2 (вложенная форма — нельзя); кнопка type="button" таблицу не отправляет */}
        <div className={u.form}>
          <label htmlFor="uluchsh-comment">{w.comment}</label>
          <textarea id="uluchsh-comment" rows={3} maxLength={ULUCHSH_COMMENT_MAX} value={comment} placeholder={w.commentHint}
            onChange={(e) => { setComment(e.target.value); setMsg(null); }} data-testid="uluchsh-comment" />
          <div className={u.actions}>
            {msg ? <span role={msg.ok ? "status" : "alert"} className={msg.ok ? u.ok : u.err}>{msg.text}</span> : null}
            <button className={`${l.btn} ${l.btnPrimary}`} type="button" onClick={() => void save()} disabled={busy || !comment.trim()}
              data-testid="uluchsh-save">
              {busy ? w.saving : w.save}
            </button>
          </div>
        </div>
      </div>
    </div>
    {zoom ? <SheetZoom src={zoom} onClose={closeZoom} /> : null}
    </>
  );
}
