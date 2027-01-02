// Приём ошибок браузера кабинета (Z3491, из обзора sup2 obzor.md строка 6): у экрана случилась ошибка — страница шлёт её сюда одним коротким запросом,
// сервер пишет ОДНУ строку в журнал (без базы). Идея — из `components/session-sync.tsx` sup2 (отправка из границы ошибки, keepalive, обрезка полей); код переписан под наш стек.
// Два куска в одном файле, без `node:`-модулей и без базы, поэтому годится и для браузера, и для сервера:
//   1. сервер: `ochistitOshibku` (что принимаем и как режем), `strokaZhurnala` (единственное, что попадает в журнал) — их зовёт `app/api/lk/client-error/route.ts`;
//   2. браузер: `sozdatOtpravku` / `sendClientError` — отправка не чаще раза в 5 секунд, наружу ошибок не бросает НИКОГДА (ошибка в самой отправке не должна ломать экран).
// В журнал идут только: сообщение (≤ 500 знаков), путь страницы без хоста и параметров (≤ 300), короткий код ошибки Next (digest). Тела запросов, куки, заголовки,
// телефоны, коды входа, адрес и устройство человека не пишем — даже если страница их прислала (берём только три известных поля, остальное отбрасываем).
// Подключать к экранам ошибок — отдельный шаг (здесь только приём и отправка).

import { HIDDEN, maskText } from "@/lib/lk/support-scrub";

export const MESSAGE_MAX = 500;
export const PATH_MAX = 300;
export const DIGEST_MAX = 32;
/** Больше этого в теле — отказ 413 (настоящий отчёт — сотни знаков; длинное — либо стек, либо мусор). */
export const BODY_MAX_BYTES = 4096;
/** Вход режем до маски: регулярки не должны гонять по мегабайту. */
const RAW_MAX = 2000;
export const THROTTLE_MS = 5000;
export const ENDPOINT = "/api/lk/client-error";

// сверх `maskText`: телефон без «+» (8 999 …, (999) …), коды входа рядом со словом «code/код», почта
const PHONE_BARE = /(?<![\w])\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}(?![\w])|(?<![\w])\d{10,}(?![\w])/g;
const CODE_WORD = /(?<![\p{L}\d_])(code|код|otp|pin)(?![\p{L}\d_])\W{0,4}\d{4,8}(?!\d)/giu;   // `\b` с кириллицей не работает — границы слов задаём сами
const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;

/** Текст без секретов: общий `maskText` (ключи, токены в адресах, «+7…», длинная «каша») плюс голые телефоны, коды и почта.
 *  Слишком длинный вход режем ДО маски, но без «хвоста» на краю: оборванный посередине токен короче 24 знаков маска не увидит. */
export function ochistitTekst(s: string): string {
  const vhod = s.length > RAW_MAX ? s.slice(0, RAW_MAX).replace(/[\w-]+$/, "") : s;
  return maskText(vhod).replace(CODE_WORD, `$1 ${HIDDEN}`).replace(PHONE_BARE, HIDDEN).replace(EMAIL, HIDDEN);
}

/** Строго до `max` знаков (с многоточием на конце, если обрезали). */
function kratko(s: string, max: number): string {
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

/** Адрес страницы → только путь: без хоста, параметров и «#…». Не адрес — пустая строка. */
export function putBezParametrov(v: unknown): string {
  if (typeof v !== "string" || v.trim() === "") return "";
  let p: string;
  try {
    p = new URL(v.trim().slice(0, RAW_MAX), "http://x.invalid").pathname;
  } catch {
    return "";
  }
  return kratko(ochistitTekst(p), PATH_MAX);
}

export type Oshibka = { message: string; path: string; digest: string };
export type Razbor = { ok: true; e: Oshibka } | { ok: false; error: "bad_body" | "bad_message" };

/** Тело запроса → запись для журнала. Берём только `message`, `url`, `digest`; остальные поля выбрасываем. Нет сообщения — отказ. */
export function ochistitOshibku(raw: unknown): Razbor {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return { ok: false, error: "bad_body" };
  const b = raw as Record<string, unknown>;
  const m = typeof b.message === "string" ? ochistitTekst(b.message).trim() : "";
  if (m === "") return { ok: false, error: "bad_message" };
  const d = typeof b.digest === "string" ? b.digest.trim() : "";
  return { ok: true, e: { message: kratko(m, MESSAGE_MAX), path: putBezParametrov(b.url), digest: /^[A-Za-z0-9_-]{1,32}$/.test(d) ? d : "" } };
}

/** Единственная строка, которая попадает в журнал сервера. */
export function strokaZhurnala(e: Oshibka): string {
  return `[lk-client-error] ${JSON.stringify({ message: e.message, path: e.path, digest: e.digest || undefined })}`;
}

// ───────────────────────── браузер ─────────────────────────

type Vhod = { message?: unknown; digest?: unknown };
export type Sreda = {
  now: () => number;
  /** `navigator.sendBeacon` или `undefined`, если нет. */
  beacon?: (url: string, data: Blob) => boolean;
  /** `fetch` (с `keepalive`); нет — не отправляем. */
  fetch?: (url: string, init: { method: "POST"; headers: Record<string, string>; body: string; keepalive: true }) => Promise<unknown> | unknown;
  /** Путь страницы (`location.pathname`); адрес с параметрами не шлём даже сами. */
  path: () => string;
};

/** Отправка с памятью «когда слали в прошлый раз». Возвращает `true`, если запрос ушёл, `false` — если слишком часто или отправить нечем. Не бросает ошибок. */
export function sozdatOtpravku(env: Sreda): (err: unknown) => boolean {
  let last = -Infinity;
  return (err) => {
    try {
      const t = env.now();
      if (t - last < THROTTLE_MS) return false;
      const v = (err && typeof err === "object" ? err : { message: err }) as Vhod;
      const body = JSON.stringify({ message: String(v.message ?? err ?? "").slice(0, RAW_MAX), url: env.path(), digest: typeof v.digest === "string" ? v.digest : undefined });
      last = t;   // считаем попытку, даже если канал откажет: иначе сломанный канал будет долбить каждую ошибку
      if (env.beacon) {
        try {
          if (env.beacon(ENDPOINT, new Blob([body], { type: "application/json" }))) return true;
        } catch {
          /* пробуем fetch */
        }
      }
      if (env.fetch) {
        void Promise.resolve(env.fetch(ENDPOINT, { method: "POST", headers: { "content-type": "application/json" }, body, keepalive: true })).catch(() => {});
        return true;
      }
      return false;
    } catch {
      return false;
    }
  };
}

/** Готовая отправка для экранов ошибок: `sendClientError(error)`. Вне браузера (рендер на сервере) ничего не делает. */
export const sendClientError: (err: unknown) => boolean = sozdatOtpravku({
  now: () => Date.now(),
  beacon: typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function" ? (u, d) => navigator.sendBeacon(u, d) : undefined,
  fetch: typeof fetch === "function" ? (u, i) => fetch(u, i) : undefined,
  path: () => (typeof location !== "undefined" ? location.pathname : ""),
});
