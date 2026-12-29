"use client";

// Форма первого экрана `/try` (план agent-trial-01, T-C; упрощена 16.12.2026 по макету «просто», владелец TG 5804): файл плана
// (PDF или фото, ≤ 15 МБ) и одна кнопка «Построить 3D» → `POST /api/trial` (multipart, потоком на сервере) → `/try/<id>`.
// Поля площади на экране НЕТ (площадь не обязательна, `lib/trial/listing-rule.ts`); скрытое поле `listing` остаётся ради ссылки
// Этажей из имени файла (T-try-imya-fajla, TG 2267): `<город>-<номер>` → `etagiLink` → сервер читает объявление.
// Почты нет до T9 (минимизация ПДн). XHR, а не fetch: на медленной связи 15 МБ грузятся долго — показываем проценты.
// Язык (план agent-trial-08, П) — тексты формы и ошибок, и он же уходит дальше: `/try/<id>?lang=…` → тур.

import { okOwnerKey } from "@/lib/trial/owner-check";
import { useRouter } from "next/navigation";
import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { newClientRef, signedInUploadError } from "@/components/trial/agent-text";
import l from "@/components/trial/landing.module.css";
import { rememberFileName } from "@/components/trial/useTrialJob";
import { listingText, parseArea } from "@/lib/trial/area-field";
import { etagiLink } from "@/lib/trial/etagi-link";
import { textOf, withLang, type TrialLang } from "@/lib/trial/i18n";
import { uploadErrorText } from "@/lib/trial/steps";

const MAX_BYTES = 15 * 1024 * 1024; // = lib/trial/config.ts:TRIAL_FILE_MAX_BYTES (серверный модуль сюда не тянем)
const TYPES = /\.(pdf|jpe?g|png|webp|avif|heic|heif)$/i; // HEIC/HEIF с iPhone: на сервере переводится в JPEG при приёме (lib/trial/heic.ts)
const size = (b: number, t: { mb: string; kb: string }, lang: TrialLang) => {
  const n = b >= 1024 * 1024 ? (b / 1024 / 1024).toFixed(1) : String(Math.max(1, Math.round(b / 1024)));
  return `${lang === "ru" ? n.replace(".", ",") : n} ${b >= 1024 * 1024 ? t.mb : t.kb}`;
};
type Reply = { status: number; body: { id?: string; url?: string; error?: string }; retryAfterSec: number | null };

function send(data: FormData, onProgress: (p: number) => void): Promise<Reply> {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", "/api/trial");
    x.responseType = "json";
    x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    x.onload = () => {
      const ra = Number(x.getResponseHeader("Retry-After"));
      resolve({ status: x.status, body: (x.response ?? {}) as Reply["body"], retryAfterSec: Number.isFinite(ra) && ra > 0 ? ra : null });
    };
    x.onerror = () => reject(new Error("network"));
    x.send(data);
  });
}

const UploadIcon = () => (
  <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 16V4M7 9l5-5 5 5" /><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
  </svg>
);

export function UploadForm({ lang, signedIn = false }: { lang: TrialLang; signedIn?: boolean }) {
  const t = textOf(lang).form;
  const router = useRouter();
  const [link, setLink] = useState(""); // скрытое `listing`: ссылка Этажей из имени файла или пусто (React сбрасывает `defaultValue` у скрытого поля — держим в состоянии)
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [over, setOver] = useState(false);
  const clientRef = useRef("");   // Z177: номер отправки для вошедшего (зона В: повтор того же номера — то же задание); новый — при смене файла и после отказа

  const choose = (f: File | undefined) => {
    setError(null);
    if (!f) return;
    if (!TYPES.test(f.name)) { setFile(null); setError(uploadErrorText("unsupported_type", lang)); return; }
    if (f.size > MAX_BYTES) { setFile(null); setError(uploadErrorText("too_large", lang)); return; }
    setFile(f);
    clientRef.current = "";
    // имя `<город>-<номер>` — ссылка Этажей в скрытом поле объявления; другое имя — поле пустое (человек ничего сюда не пишет)
    setLink(etagiLink(f.name) ?? "");
  };
  const drop = (e: DragEvent<HTMLLabelElement>) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files[0]); };

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!file) { setError(uploadErrorText("no_file", lang)); return; }
    const fd = new FormData(e.currentTarget);
    const a = parseArea(String(fd.get("area") ?? ""));            // площадь НЕ обязательна: пусто — как раньше; не число — просим поправить, не отправляем
    if (!a.ok) { setError(t.areaBad); return; }
    const data = new FormData();
    data.set("listing", listingText(String(fd.get("listing") ?? ""), a.m2, lang)); // скрытое поле (ссылка из имени файла; тесты кладут значение туда) + строка площади
    // TODO(legal): строка согласия — решение владельца
    data.set("consent", "yes");
    if (signedIn) { clientRef.current ||= newClientRef(); data.set("clientRef", clientRef.current); }
    data.set("file", file);
    setError(null);
    setProgress(0);
    try {
      const r = await send(data, setProgress);
      if (r.status === 201 && r.body.url) {
        if (r.body.id) rememberFileName(r.body.id, file.name);
        // ссылка владельца (`/try?o=…`, T-try-etazhi-1): ключ едет дальше на страницу задания — по готовности она ведёт на страницу проверки
        const o = new URLSearchParams(window.location.search).get("o");
        const to = withLang(r.body.url, lang);
        router.push(o && okOwnerKey(o) ? `${to}${to.includes("?") ? "&" : "?"}o=${o}` : to);
        return;
      }
      clientRef.current = "";                                                   // отказ — следующая попытка получит новый номер
      setError(signedIn ? signedInUploadError(r.body.error, lang, r.retryAfterSec) : uploadErrorText(r.body.error, lang, r.retryAfterSec));
    } catch {
      setError(uploadErrorText(undefined, lang));
    }
    setProgress(null);
  };

  const busy = progress !== null;
  return (
    <form className={l.upload} onSubmit={submit} noValidate>
      <label className={l.drop} data-over={over ? "1" : "0"} onDrop={drop}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}>
        <UploadIcon />
        {file ? (
          <div><b>{file.name}</b><span>{size(file.size, t, lang)} · <u>{t.chooseOther}</u></span></div>
        ) : (
          <div><b>{t.drop}</b><span>{t.kinds} · <u>{t.choose}</u></span></div>
        )}
        <input type="file" name="file" accept=".pdf,.jpg,.jpeg,.png,.webp,.avif,.heic,.heif,application/pdf,image/jpeg,image/png,image/webp,image/avif,image/heic,image/heif"
          className="sr-only" onChange={(e) => choose(e.target.files?.[0])} disabled={busy} />
      </label>
      <input type="hidden" name="listing" data-testid="try-listing" value={link} readOnly />
      <label className={l.area}>
        <input type="text" name="area" data-testid="try-area" inputMode="decimal" autoComplete="off" maxLength={9} disabled={busy}
          aria-label={t.areaLabel} placeholder={t.areaPlaceholder} onInput={() => { if (error === t.areaBad) setError(null); }} />
        <span aria-hidden="true">{t.areaUnit}</span>
      </label>
      {error ? <p className={l.err} role="alert">{error}</p> : null}
      <button className={`${l.btn} ${l.btnPrimary} ${l.build}`} type="submit" disabled={busy}>
        {busy ? `${t.uploading} ${Math.round((progress ?? 0) * 100)}%` : t.upload}
      </button>
    </form>
  );
}
