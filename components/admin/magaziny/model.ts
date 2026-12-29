// «Каталог → Магазины» (Z177-n59b): подписи, цвета и правила показа поверх контракта `contracts/magaziny.ts` (a14). Чистые функции, без обращения к сети —
// покрыты тестом `tests/unit/z177-n59b-magaziny.test.ts`. Полей сверх контракта не придумываем: что показать, решает ответ ручки.

import type { Fid, ItogFida, Nalichie, Sostoyanie, StadiyaStatus, StatusMagazina, TovaryZapros } from "@/contracts/magaziny";
import { fmtDay } from "@/lib/admin/dates";

/** Пять стадий пути товара в 3D — по порядку конвейера (владелец 29.12): выбор → загрузка → габариты → стили → модель. Порядок ключей — `STADII` контракта. */
export const STAGES = ["Выбор", "Загрузка", "Габариты", "Стили", "Модель"] as const;

/** ✓ прошёл · ✕ не прошёл · ⏳ в работе · ○ не дошёл · — не нужна. */
export const STAGE_GLYPH: Record<StadiyaStatus, string> = { ok: "✓", net: "✕", zhdet: "⏳", ne_doshel: "○", ne_nuzhno: "—" };
export const STAGE_WORD: Record<StadiyaStatus, string> = { ok: "прошёл", net: "не прошёл", zhdet: "в работе", ne_doshel: "не дошёл", ne_nuzhno: "не нужна" };
export const STAGE_TONE: Record<StadiyaStatus, "success" | "error" | "warning" | "gray"> = { ok: "success", net: "error", zhdet: "warning", ne_doshel: "gray", ne_nuzhno: "gray" };
/** Порядок легенды над списком. */
export const STAGE_LEGEND: readonly StadiyaStatus[] = ["ok", "net", "zhdet", "ne_doshel", "ne_nuzhno"];

/** Четыре состояния товара (фильтр «Все · Модель есть · Годен · Не годен · Не нужна»). */
export const SOST_LABEL: Record<Sostoyanie, string> = { model_est: "Модель есть", goden: "Годен", ne_goden: "Не годен", ne_nuzhna: "Не нужна" };
export const SOST_COLOR: Record<Sostoyanie, "success" | "gray" | "error"> = { model_est: "success", goden: "gray", ne_goden: "error", ne_nuzhna: "gray" };
export const SOST_ORDER: readonly Sostoyanie[] = ["model_est", "goden", "ne_goden", "ne_nuzhna"];

export const NAL_LABEL: Record<Nalichie, string> = { "есть": "Есть", "нет": "Нет", "?": "?" };
export const NAL_COLOR: Record<Nalichie, "success" | "error" | "gray"> = { "есть": "success", "нет": "error", "?": "gray" };

export const STATUS_COLOR: Record<StatusMagazina, "success" | "warning" | "error"> = { "Успех": "success", "Карантин": "warning", "Пусто": "error", "Устарел": "warning" };
export const ITOG_LABEL: Record<ItogFida, StatusMagazina> = { ok: "Успех", shrunk: "Карантин", stale: "Устарел", empty: "Пусто" };

export const STIL_LABEL: Record<string, string> = { sovremennyj: "современный", minimalizm: "минимализм", neoklassika: "неоклассика", skandi: "сканди", dzhapandi: "джапанди", loft: "лофт" };

/** Что видно у «Принять всё равно» и в плашке карантина: сколько принято от нормы. */
export const quarantineLine = (f: Fid, was: number | null): string | null =>
  f.karantin && f.dolya_pct !== null ? `${num(f.prinyato)}${was ? ` из ${num(was)}` : ""} (${Math.round(f.dolya_pct)} %) · ниже ${f.porog_pct} % · каталог не тронут` : null;

/** Число с неразрывными пробелами («23 009»). */
export const num = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
export const rub = (n: number | null): string => (n === null ? "—" : `${num(Math.round(n))} ₽`);
export const dash = (v: string | number | null | undefined): string => (v === null || v === undefined || v === "" ? "—" : String(v));

/** Свежесть: точка у времени (зелёная — сегодня, жёлтая — вчера, красная — раньше). */
export type Fresh = "fresh" | "stale" | "dead";
export const FRESH_DOT: Record<Fresh, string> = { fresh: "bg-utility-green-500", stale: "bg-utility-yellow-500", dead: "bg-utility-red-500" };
export type Stamp = { label: string; fresh: Fresh | "none" };

const hm = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const ymd = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/London" });
const dayNo = (d: Date): number => Date.parse(ymd.format(d)) / 86_400_000;

/** «06:10» сегодня, «вчера», дальше — «23 дек»; нет даты — «—». `now` — для тестов. */
export function stampOf(iso: string | null, now: Date = new Date()): Stamp {
  if (!iso) return { label: "—", fresh: "none" };
  const d = new Date(iso);
  const age = dayNo(now) - dayNo(d);
  if (age <= 0) return { label: hm.format(d), fresh: "fresh" };
  if (age === 1) return { label: "вчера", fresh: "stale" };
  return { label: fmtDay(iso), fresh: "dead" };
}

/** Страница списка товаров → строка запроса ручки (пустые фильтры не шлём). */
export function tovaryParams(q: Partial<TovaryZapros> & { page?: number }): string {
  const p = new URLSearchParams();
  if (q.q?.trim()) p.set("q", q.q.trim());
  if (q.fid && q.fid !== "all") p.set("fid", q.fid);
  if (q.nalichie) p.set("nalichie", q.nalichie);
  if (q.sostoyanie) p.set("sostoyanie", q.sostoyanie);
  p.set("page", String(q.page ?? 1));
  return p.toString();
}

export type ListQuery = { q: string; fid: string; nalichie: "all" | Nalichie; sostoyanie: "all" | Sostoyanie; page: number };
export const DEFAULT_QUERY: ListQuery = { q: "", fid: "all", nalichie: "all", sostoyanie: "all", page: 1 };
export const toZapros = (q: ListQuery): Partial<TovaryZapros> => ({
  q: q.q, fid: q.fid, nalichie: q.nalichie === "all" ? undefined : q.nalichie, sostoyanie: q.sostoyanie === "all" ? undefined : q.sostoyanie, page: q.page,
});
/** Есть что сбрасывать («Ничего не найдено» + «Сбросить фильтры» вместо «Товаров нет»). */
export const isFiltered = (q: ListQuery): boolean => q.q.trim() !== "" || q.fid !== "all" || q.nalichie !== "all" || q.sostoyanie !== "all";

export const shopHref = (mid: number, tab?: "tovary" | "fidy"): string => `/admin/magaziny/${mid}${tab === "fidy" ? "?tab=fidy" : ""}`;
export const productHref = (mid: number, id: string): string => `/admin/magaziny/${mid}/tovar/${encodeURIComponent(id)}`;
export const feedHref = (mid: number, feed: string): string => `/admin/magaziny/${mid}/fid/${encodeURIComponent(feed)}`;
export const SHOPS_HREF = "/admin/magaziny";

/** Имя фида в списке и фильтре: единственный — «Основной», иначе «Фид 1», «Фид 2». Своих названий у фидов в контракте нет. */
export const feedName = (index: number, total: number): string => (total <= 1 ? "Основной" : `Фид ${index + 1}`);

/** Диапазон «1–50 из 23 009»; пусто — «0». */
export const rangeText = (page: number, perPage: number, shown: number, total: number): string =>
  shown === 0 ? "0" : `${num((page - 1) * perPage + 1)}–${num((page - 1) * perPage + shown)} из ${num(total)}`;

/** Адрес магазина для «Сайт ↗»: только http(s). */
export const safeUrl = (u: string | null | undefined): string | null => (u && /^https?:\/\//i.test(u) ? u : null);
