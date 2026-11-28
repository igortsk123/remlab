// «Спросить площади» (план try-ploshchadi-01): чистые функции формы — разбор числа из поля, подстановка «с плана», сборка тела ответа и
// разбор отказа сервера. Без React: проверяет `tests/unit/trial-areas-form.test.ts`.

import type { TrialAreasIn, TrialJobView } from "@/contracts/trial";
import type { Doubt } from "@/lib/trial/areas-check";
import { ROOM_M2, TOTAL_M2 } from "@/lib/trial/areas-check";
import type { TrialLang } from "@/lib/trial/i18n";

export type AskView = NonNullable<TrialJobView["ask"]>;

/** Число из поля: «6,5», «6.5», «45 м²» → число; пусто → null; не число → "bad". */
export function parseM2(raw: string): number | null | "bad" {
  const s = raw.trim().replace(/\s+/g, "").replace(/(м²|м2|кв\.?м|m²|m2|sqm)$/i, "").replace(",", ".");
  if (!s) return null;
  if (!/^\d{1,4}(\.\d{1,2})?$/.test(s)) return "bad";
  const v = Number(s);
  return Number.isFinite(v) ? v : "bad";
}

/** Найденная на плане площадь — в поле: «6,0», «2,7» (RU — запятая, EN — точка). */
export function showM2(v: number, lang: TrialLang): string {
  const t = Number.isInteger(v) ? v.toFixed(1) : String(v);
  return lang === "ru" ? t.replace(".", ",") : t;
}

/** Точка комнаты на листе (сетка 0–1000) → CSS-проценты; значок поднят над подписью (макет: `top: calc(y% − 22px)`). */
export const dotPos = (r: { x: number; y: number }) => ({ left: `${r.x / 10}%`, top: `calc(${r.y / 10}% - 22px)` });

export type FormValues = { total: string; rooms: Record<number, string> };
export type Built = { ok: true; body: Pick<TrialAreasIn, "total" | "rooms"> | "skip" } | { ok: false; field: string; why: "bad" | "range" };

/** Поля → тело ответа. Нечего слать (всё пусто) — "skip": «Продолжить» с пустой формой равно «Пропустить». Число вне пределов — отказ на месте. */
export function buildAnswer(ask: Pick<AskView, "rooms">, v: FormValues): Built {
  const total = parseM2(v.total);
  if (total === "bad") return { ok: false, field: "total", why: "bad" };
  if (total !== null && (total < TOTAL_M2.min || total > TOTAL_M2.max)) return { ok: false, field: "total", why: "range" };
  const rooms: { n: number; m2: number }[] = [];
  for (const r of ask.rooms) {
    const m2 = parseM2(v.rooms[r.n] ?? "");
    if (m2 === "bad") return { ok: false, field: `room:${r.n}`, why: "bad" };
    if (m2 === null) continue;
    if (m2 < ROOM_M2.min || m2 > ROOM_M2.max) return { ok: false, field: `room:${r.n}`, why: "range" };
    rooms.push({ n: r.n, m2 });
  }
  // «с плана» подставленное и не тронутое — не ответ человека
  const changed = rooms.filter((x) => { const row = ask.rooms.find((r) => r.n === x.n); return !row || row.areaM2 === null || Math.abs(row.areaM2 - x.m2) > 0.05; });
  if (total === null && changed.length === 0) return { ok: true, body: "skip" };
  return { ok: true, body: { total, rooms } };
}

/** Начальные значения: найденное на плане уже стоит в поле. */
export function initialValues(ask: Pick<AskView, "rooms">, lang: TrialLang): FormValues {
  return { total: "", rooms: Object.fromEntries(ask.rooms.filter((r) => r.areaM2 !== null).map((r) => [r.n, showM2(r.areaM2 as number, lang)])) };
}

export type AreasFail = { kind: "doubt"; doubt: Doubt } | { kind: "field"; field: string | null; why: "bad" | "range" } | { kind: "other"; code: string };

/** Отказ ручки `/areas` → что показать: «проверьте цифры» (можно подтвердить), число не принято, прочее (код — для общей строки). */
export function failOf(status: number, j: { error?: unknown; doubt?: unknown }): AreasFail {
  if (status === 409 && j.error === "check_figures" && j.doubt && typeof j.doubt === "object") return { kind: "doubt", doubt: j.doubt as Doubt };
  if (status === 422 || (status === 400 && j.error === "empty")) return { kind: "field", field: null, why: "range" };
  return { kind: "other", code: typeof j.error === "string" ? j.error : "error" };
}

/** Показывать ли вопрос: он есть, человек ещё не ответил, ключ правки есть. */
export const askOpen = (job: Pick<TrialJobView, "ask">, k: string | null): boolean =>
  !!k && /^[A-Za-z0-9_-]{22}$/.test(k) && job.ask !== null && job.ask.answered === null;
