// «Каталог → Магазины» (Z177-n59b): подписи, цвета и правила показа поверх контракта `contracts/magaziny.ts` (a14). Чистые функции, без обращения к сети —
// покрыты тестом `tests/unit/z177-n59b-magaziny.test.ts`. Полей сверх контракта не придумываем: что показать, решает ответ ручки.

import type { Fid, ItogFida, Nalichie, Sostoyanie, StadiyaStatus, StatusMagazina, TovaryZapros } from "@/contracts/magaziny";
import { fmtDay } from "@/lib/admin/dates";
import type { StatusProverki } from "@/components/admin/magaziny/proverka";

/** Пять стадий пути товара в 3D — по порядку конвейера (владелец 29.12): выбор → загрузка → габариты → стили → модель. Порядок ключей — `STADII` контракта. */
export const STAGES = ["Выбор", "Загрузка", "Габариты", "Стили", "Модель"] as const;

/** Три значка пути в 3D (макет Z4600 п. 2, без жаргона для менеджера): ✓ пройдено · ! замечание · · ещё нет. ОДИН словарь: из него берут и легенда над списком, и значки в строках. */
export type ZnachokKey = "ok" | "zamechanie" | "eshche_net";
export type ZnachokTone = "success" | "error" | "gray";
export const ZNACHOK: Record<ZnachokKey, { glyph: string; word: string; tone: ZnachokTone }> = {
  ok: { glyph: "✓", word: "пройдено", tone: "success" },
  zamechanie: { glyph: "!", word: "замечание", tone: "error" },
  eshche_net: { glyph: "·", word: "ещё нет", tone: "gray" },
};
/** Какой из трёх значков у какого из пяти состояний: «не прошёл» — замечание; «в работе», «не дошёл», «не нужна» — один значок «ещё нет». */
export const STAGE_ZNACHOK: Record<StadiyaStatus, ZnachokKey> = { ok: "ok", net: "zamechanie", zhdet: "eshche_net", ne_doshel: "eshche_net", ne_nuzhno: "eshche_net" };
/** Значок и цвет строки — производные от словаря и соответствия выше, отдельных «второй копии» нет. */
export const STAGE_GLYPH: Record<StadiyaStatus, string> = Object.fromEntries((Object.keys(STAGE_ZNACHOK) as StadiyaStatus[]).map((s) => [s, ZNACHOK[STAGE_ZNACHOK[s]].glyph])) as Record<StadiyaStatus, string>;
export const STAGE_TONE: Record<StadiyaStatus, ZnachokTone> = Object.fromEntries((Object.keys(STAGE_ZNACHOK) as StadiyaStatus[]).map((s) => [s, ZNACHOK[STAGE_ZNACHOK[s]].tone])) as Record<StadiyaStatus, ZnachokTone>;
/** Цвет плашки «на каком этапе остановился» в карточке конвейера (PipelineCard) — прежний, пятицветный: это не значок ряда, а плашка с названием состояния, значок «ещё нет» её не касается. */
export const STAGE_PILL_TONE: Record<StadiyaStatus, "success" | "error" | "warning" | "gray"> = { ok: "success", net: "error", zhdet: "warning", ne_doshel: "gray", ne_nuzhno: "gray" };
/** Точное слово состояния — в подсказке значка (наведение, чтение с экрана) и по нажатию на телефоне; значок у трёх состояний один. */
export const STAGE_WORD: Record<StadiyaStatus, string> = { ok: "прошёл", net: "не прошёл", zhdet: "в работе", ne_doshel: "не дошёл", ne_nuzhno: "не нужна" };
/** Порядок легенды над списком: три значка. */
export const STAGE_LEGEND: readonly ZnachokKey[] = ["ok", "zamechanie", "eshche_net"];

/** Четыре состояния товара (фильтр «Все · Модель есть · Годен · Не годен · Не нужна»). */
export const SOST_LABEL: Record<Sostoyanie, string> = { model_est: "Модель есть", goden: "Годен", ne_goden: "Не годен", ne_nuzhna: "Не нужна" };
export const SOST_COLOR: Record<Sostoyanie, "success" | "gray" | "error"> = { model_est: "success", goden: "gray", ne_goden: "error", ne_nuzhna: "gray" };
export const SOST_ORDER: readonly Sostoyanie[] = ["model_est", "goden", "ne_goden", "ne_nuzhna"];

export const NAL_LABEL: Record<Nalichie, string> = { "есть": "Есть", "нет": "Нет", "?": "Нет данных" };
export const NAL_COLOR: Record<Nalichie, "success" | "error" | "gray"> = { "есть": "success", "нет": "error", "?": "gray" };

/** Статус магазина: Успех · Карантин · Давно не обновлялся · Не запускался · Пусто (владелец TG 735: ничего не убираем). «Требуют внимания» — Карантин и «Давно не обновлялся». */
export const STATUS_COLOR: Record<StatusMagazina, "success" | "warning" | "error" | "gray"> = { "Успех": "success", "Карантин": "warning", "Давно не обновлялся": "error", "Не запускался": "gray", "Пусто": "error" };
/** Итог последнего забора фида словами (в карточке фида). */
export const ITOG_COLOR: Record<ItogFida, "success" | "warning" | "error" | "gray"> = { ok: "success", shrunk: "warning", stale: "error", empty: "gray", net_zapuskov: "gray" };
export const ITOG_LABEL: Record<ItogFida, string> = { ok: "Успех", shrunk: "Карантин", stale: "Давно не обновлялся", empty: "Пусто", net_zapuskov: "Не запускался" };

/** Число или «нет данных» (фид не отдаёт наличие — это не 0). */
/** «из них принято» у числа «Модель есть» (владелец TG 870): принятые a5 ручка пока не отдаёт — тогда «нет данных». Поле — `model_prinyato` (имя предложено a14). */
export const prinyatoNote = (src: object | null | undefined): string => `из них принято ${numOrNone((src as { model_prinyato?: number | null } | null | undefined)?.model_prinyato ?? null)}`;

export const numOrNone = (n: number | null): string => (n === null ? "нет данных" : num(n));

/** Что показать под «3D» у товара: «Модель есть» — замечание (не причина), остальным — причина. */
export const noteOf = (t: { sostoyanie: Sostoyanie; prichina: string | null; zamechanie?: string | null }): string | null =>
  t.sostoyanie === "model_est" ? (t.zamechanie ?? null) : t.prichina;

export const STIL_LABEL: Record<string, string> = { sovremennyj: "современный", minimalizm: "минимализм", neoklassika: "неоклассика", skandi: "сканди", dzhapandi: "джапанди", loft: "лофт" };

/** Плашка карантина: сколько принято от нормы. */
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

/** «Снимок на 06:10» (сегодня) или «28.12 11:38» (раньше), Лондон; нет — «—». */
/** «запуск 29.12, 11:38» — время последнего успешного обновления (макет v5); нет — «не запускался». */
export function runStamp(iso: string | null): string {
  if (!iso) return "не запускался";
  const d = new Date(iso);
  const [, m, day] = ymd.format(d).split("-");
  return `запуск ${day}.${m}, ${hm.format(d)}`;
}

export function snapshotTime(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (dayNo(now) - dayNo(d) <= 0) return hm.format(d);
  const [, m, day] = ymd.format(d).split("-");
  return `${day}.${m} ${hm.format(d)}`;
}

/** Состояние снимка для метки в шапке: «нет» — файла нет; «устарел» — старше срока (часы из ответа ручки); «свежий». Цифры при этом не прячем. */
export type SnapshotState = { kind: "net" | "ustarel" | "svezhij"; at: string | null };
/** Жёлтая полоса «Данные устарели» — только когда снимку больше суток (по времени файла); срок из ответа ручки короче суток полосу не включает (c5, 29.12). */
export const SNIMOK_USTAREL_H = 24;
export function snapshotState(iso: string | null, staleAfterH: number, now: Date = new Date()): SnapshotState {
  if (!iso) return { kind: "net", at: null };
  const limitH = Math.max(staleAfterH, SNIMOK_USTAREL_H);
  return { kind: now.getTime() - new Date(iso).getTime() > limitH * 3_600_000 ? "ustarel" : "svezhij", at: iso };
}

/** Страница списка товаров → строка запроса ручки (пустые фильтры не шлём). */
export function tovaryParams(q: Partial<TovaryZapros> & { page?: number }): string {
  const p = new URLSearchParams();
  if (q.q?.trim()) p.set("q", q.q.trim());
  if (q.fid && q.fid !== "all") p.set("fid", q.fid);
  if (q.nalichie) p.set("nalichie", q.nalichie);
  if (q.sostoyanie) p.set("sostoyanie", q.sostoyanie);
  if (q.status) p.set("status", q.status);
  p.set("page", String(q.page ?? 1));
  return p.toString();
}

export type ListQuery = { q: string; fid: string; nalichie: "all" | Nalichie; sostoyanie: "all" | Sostoyanie; proverka: "all" | StatusProverki; page: number };
export const DEFAULT_QUERY: ListQuery = { q: "", fid: "all", nalichie: "all", sostoyanie: "all", proverka: "all", page: 1 };
export const toZapros = (q: ListQuery): Partial<TovaryZapros> => ({
  q: q.q, fid: q.fid, nalichie: q.nalichie === "all" ? undefined : q.nalichie, sostoyanie: q.sostoyanie === "all" ? undefined : q.sostoyanie, page: q.page,
  ...(q.proverka === "all" ? {} : { status: q.proverka }),
});
/** Ссылка «Скачать список (CSV)»: те же фильтры, что у списка, все найденные товары (ручка `tovary.csv`; кнопку показываем владельцу, сама ручка — по входу администратора; страница в запросе не нужна). */
export const csvHref = (mid: number, q: ListQuery): string => {
  const p = new URLSearchParams(tovaryParams(toZapros(q)));
  p.delete("page");
  const s = p.toString();
  return `/api/admin/magaziny/${mid}/tovary.csv${s ? `?${s}` : ""}`;
};
/** Есть что сбрасывать («Ничего не найдено» + «Сбросить фильтры» вместо «Товаров нет»). */
export const isFiltered = (q: ListQuery): boolean => q.q.trim() !== "" || q.fid !== "all" || q.nalichie !== "all" || q.sostoyanie !== "all" || q.proverka !== "all";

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
