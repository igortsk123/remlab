// Z177-q19 (У3 консоли «Проверка API»): запрос, который СПИШЕТ планировку (загрузка `plans.post`, продление `plan.extend`) — ЧИСТАЯ логика, без React и сети.
// ТЗ `api-konsol-spec.md` § 4.3: своё окно подтверждения (не `confirm()`), «Да» отключается на время запроса, `externalRef` один на файл, предупреждение
// «этот файл уже отправляли», в рабочем режиме — флажок + слово. Решает всё равно СЕРВЕР (С2 a10: `POST /api/lk/api-proverka/confirm?op=&ref=` → `{ nonce }`
// на 2 минуты, списывающий запрос — с заголовками `x-proverka-confirm` и `x-proverka-ref`); окно — чтобы человек понял, что тратит, и не нажал дважды.
// Слова — ключи `api-konsol-teksty.md` (warn.*, err.*), сами тексты берёт экран (`lib/lk/api-proverka-teksty.ts`, q14).

import { tekst, type KlyuchTeksta, type Yazyk } from "@/lib/lk/api-proverka-teksty";

export type SpisOp = "plans.post" | "plan.extend";
export type Mode = "test" | "live";
/** Слово, которое ждёт сервер (`lib/lk/api-proverka-pravila.ts:SLOVO_LIVE`); на экране по-английски человек вводит DEDUCT — отправляем всё равно это. */
export const SLOVO_SERVER = "СПИСАТЬ";
const SLOVA: Record<"ru" | "en", string> = { ru: "СПИСАТЬ", en: "DEDUCT" };

// ── номер заказа: один на файл ────────────────────────────────────────────────────────────────────────────────────────────────────────
export type FileId = { name: string; size: number; lastModified: number };
export const fileKey = (f: FileId): string => `${f.size}:${f.lastModified}:${f.name}`;
const REF_RE = /^[A-Za-z0-9_.:-]{1,80}$/;                                        // как `REF_RE` С2: иначе сервер ответит bad_ref

/** Память страницы: какой номер у файла по умолчанию и с какими номерами файл уже отправляли. Только в памяти, ключа тут нет. */
export class Nomera {
  private avto = new Map<string, string>();
  private poslano = new Map<string, string[]>();
  constructor(private readonly now: () => Date = () => new Date(), private readonly rnd: () => string = () => Math.random().toString(36).slice(2, 6)) {}

  /** Номер для отправки: введённый человеком (если годится) или номер по умолчанию — ОДИН на файл, повтор не создаёт второй заказ. */
  nomer(f: FileId, vvel: string): string {
    const v = vvel.trim();
    if (v) return v;
    const k = fileKey(f);
    let a = this.avto.get(k);
    if (!a) {
      const d = this.now(), p = (x: number) => String(x).padStart(2, "0");
      a = `proverka-${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}-${this.rnd()}`;
      this.avto.set(k, a);
    }
    return a;
  }
  /** Тот же файл уже уходил под ДРУГИМ номером → тот номер (окно предупредит: второй заказ, вторая планировка). Тем же номером — не предупреждаем: API вернёт тот же заказ. */
  uzhe(f: FileId, ref: string): string | null {
    return (this.poslano.get(fileKey(f)) ?? []).find((r) => r !== ref) ?? null;
  }
  /** Сервер принял (201/200) — запомнить. */
  zapomnit(f: FileId, ref: string): void {
    const k = fileKey(f), was = this.poslano.get(k) ?? [];
    if (!was.includes(ref)) this.poslano.set(k, [...was, ref]);
  }
}
export const nomerGoden = (ref: string): boolean => REF_RE.test(ref);

// ── окно подтверждения ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
export type Tekst = { key: KlyuchTeksta; vars?: Record<string, string | number> };   // ключ словаря, не строка: опечатка = ошибка tsc, а не сырой ключ на экране (r17)
export type Okno = { zagolovok: Tekst; fajl: Tekst | null; tekst: Tekst; preduprezhdenie: Tekst | null; flazhok: Tekst | null; slovo: Tekst | null; knopka: Tekst };

/** «850 КБ», «2,3 МБ» — размер файла в окне (по-английски «850 KB», «2.3 MB»). */
export function razmer(bytes: number, lang: Yazyk = "ru"): string {
  if (bytes < 1024 * 1024) return tekst("unit.kb", lang, { n: Math.max(1, Math.round(bytes / 1024)) });
  const mb = (bytes / 1024 / 1024).toFixed(1);
  return tekst("unit.mb", lang, { n: lang === "ru" ? mb.replace(".", ",") : mb });
}

/** Что написать в окне. `ostatok` — из последнего `GET /limit` (нет — без чисел «до → после» не обещаем). */
export function okno(a: { op: SpisOp; mode: Mode; ostatok: number | null; uzhe?: string | null; ref?: string; srokDo?: string; file?: FileId; lang?: Yazyk }): Okno {
  const live = a.mode === "live";
  const vars = a.ostatok === null ? undefined : { n: a.ostatok, m: Math.max(0, a.ostatok - 1) };
  const tekst: Tekst = a.op === "plan.extend" ? { key: "warn.extend", vars: { ref: a.ref ?? "", date: a.srokDo ?? "" } } : { key: live ? "warn.live" : "warn.test", vars };
  return {
    zagolovok: { key: "warn.title" },
    fajl: a.op === "plans.post" && a.file ? { key: "warn.file", vars: { name: a.file.name, size: razmer(a.file.size, a.lang), ref: a.ref ?? "" } } : null,
    tekst,
    preduprezhdenie: a.op === "plans.post" && a.uzhe ? { key: "warn.twice", vars: { ref: a.uzhe } } : null,
    flazhok: live ? { key: "warn.live.check" } : null,
    slovo: live ? { key: "warn.live.type" } : null,
    knopka: { key: a.op === "plan.extend" ? "warn.confirm.extend" : "warn.confirm" },
  };
}

/** Слово введено верно — на языке экрана, без учёта регистра и пробелов по краям. */
export const slovoVerno = (vvel: string, lang: "ru" | "en"): boolean => vvel.trim().toUpperCase() === SLOVA[lang];

// ── ход: окно → подтверждение → отправка; второе нажатие во время запроса — ничего не делает ─────────────────────────────────────────
export type Faza = "zakryto" | "okno" | "podtverzhdaem" | "otpravlyaem";
export type Hod = { faza: Faza; flazhok: boolean; slovo: string };
export const nachalo = (): Hod => ({ faza: "zakryto", flazhok: false, slovo: "" });

/** Можно ли нажать «Да»: окно открыто, ничего не летит, в рабочем режиме — флажок и слово. */
export const mozhnoDa = (h: Hod, mode: Mode, lang: "ru" | "en"): boolean =>
  h.faza === "okno" && (mode === "test" || (h.flazhok && slovoVerno(h.slovo, lang)));

export type Sobytie =
  | { k: "otkryt" } | { k: "otmena" } | { k: "flazhok"; on: boolean } | { k: "slovo"; v: string }
  | { k: "da"; mode: Mode; lang: "ru" | "en" } | { k: "nonce" } | { k: "otvet" } | { k: "sboj" };

/** Чистый переход. «Да» дважды подряд / во время запроса — тот же ход (защита от двойного нажатия); ответ или сбой — окно закрыто, флажок и слово сброшены. */
export function shag(h: Hod, e: Sobytie): Hod {
  switch (e.k) {
    case "otkryt": return h.faza === "zakryto" ? { ...nachalo(), faza: "okno" } : h;
    case "otmena": return h.faza === "okno" ? nachalo() : h;              // во время запроса отменить нельзя — запрос уже ушёл
    case "flazhok": return h.faza === "okno" ? { ...h, flazhok: e.on } : h;
    case "slovo": return h.faza === "okno" ? { ...h, slovo: e.v } : h;
    case "da": return mozhnoDa(h, e.mode, e.lang) ? { ...h, faza: "podtverzhdaem" } : h;
    case "nonce": return h.faza === "podtverzhdaem" ? { ...h, faza: "otpravlyaem" } : h;
    case "otvet": case "sboj": return h.faza === "podtverzhdaem" || h.faza === "otpravlyaem" ? nachalo() : h;
  }
}

/** Подсказка под кнопкой: во время запроса — «Отправляем…»; нажали «Да» ещё раз — «Запрос уже идёт — второй раз нажимать не нужно». */
export function podskazka(h: Hod, nazhaliEshche: boolean): Tekst | null {
  if (h.faza !== "podtverzhdaem" && h.faza !== "otpravlyaem") return null;
  return { key: nazhaliEshche ? "warn.double" : "warn.sending" };
}

// ── запросы по договору С2 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
/** Запрос подтверждения: `POST /api/lk/api-proverka/confirm?op=&ref=` (+ `p` владельца); в рабочем режиме — тело со словом сервера. */
export function zaprosPodtverzhdeniya(a: { op: SpisOp; ref: string; mode: Mode; p?: string }): { url: string; init: RequestInit } {
  const q = new URLSearchParams({ op: a.op, ref: a.ref, ...(a.p ? { p: a.p } : {}) });
  return { url: `/api/lk/api-proverka/confirm?${q}`, init: { method: "POST", headers: { "content-type": "application/json" }, body: a.mode === "live" ? JSON.stringify({ slovo: SLOVO_SERVER }) : "{}" } };
}
/** Ответ на запрос подтверждения → заголовки списывающего запроса или отказ. `{ required: false }` — прежний тест-сайт, подтверждение не нужно. */
export function zagolovkiSpisaniya(status: number, body: unknown, ref: string): { ok: true; headers: Record<string, string> } | { ok: false; oshibka: Tekst } {
  const b = (body ?? {}) as { nonce?: unknown; required?: unknown; error?: unknown };
  if (status === 200 && b.required === false) return { ok: true, headers: {} };
  if (status === 200 && typeof b.nonce === "string" && b.nonce) return { ok: true, headers: { "x-proverka-confirm": b.nonce, "x-proverka-ref": ref } };
  return { ok: false, oshibka: oshibkaSpisaniya(status, b.error) ?? { key: "err.unknown" } };
}
/** Отказы, что бывают только у списания (С2) → ключ текста; прочие коды (401/402/429/5xx) — общие подсказки по коду (У6, q14), здесь null.
 *  409 — подтверждение не прошло: ничего не списано, нажать ещё раз (ключ `err.confirm` — в словаре с r17; до того его там не было и экран показал бы сырой ключ). */
export function oshibkaSpisaniya(status: number, error: unknown): Tekst | null {
  const e = typeof error === "string" ? error : "";
  if (status === 403 && e === "read_only") return { key: "err.read_only" };
  if (status === 409 && (e === "confirm_required" || e === "confirm_used")) return { key: "err.confirm" };
  if (status === 400 && e === "slovo_required") return { key: "warn.live.type" };
  return null;
}
