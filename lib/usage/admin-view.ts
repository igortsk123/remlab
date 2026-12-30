// «Админ → Ссылки покупателей» (Z149 шаг 5, макет d1 Z177-q6): чистые функции показа — без React и без базы (тесты — tests/unit/usage-admin-view.test.ts).
// Данные приходят из GET /api/usage/admin (контракт s4: `lib/usage/admin-report.ts`); здесь только слова, числа и состояния экрана.

import type { AdminUsage, CardEvent, CardVisit, DeviceShare, FunnelStep } from "@/lib/usage/admin-report";

export const PERIODS: { days: number; label: string }[] = [{ days: 7, label: "7 дней" }, { days: 30, label: "30 дней" }, { days: 90, label: "90 дней" }];
export const DEFAULT_DAYS = 30;
export const PAGE_LIMITS = { first: 100, more: 200 } as const;

export type Filters = { partner: string; agent: string; days: number; test: boolean; limit: number };
export const DEFAULT_FILTERS: Filters = { partner: "", agent: "", days: DEFAULT_DAYS, test: false, limit: PAGE_LIMITS.first };

const TZ = "Europe/London";
const ymd = (d: Date) => d.toISOString().slice(0, 10);

/** Параметры запроса к ручке (`?partner=&agent=&from=&to=&test=&limit=`): лишнее не шлём; период — `days` дней по сегодняшний день включительно. */
export function queryOf(f: Filters, now = new Date()): string {
  const q = new URLSearchParams();
  if (f.partner) q.set("partner", f.partner);
  if (f.partner && f.agent) q.set("agent", f.agent);   // агент — только внутри компании
  q.set("from", ymd(new Date(now.getTime() - (f.days - 1) * 86_400_000)));
  q.set("to", ymd(now));
  if (f.test) q.set("test", "1");
  if (f.limit !== PAGE_LIMITS.first) q.set("limit", String(f.limit));
  return q.toString();
}

/** Фильтры, отличающиеся от начальных, — чипы с «×» (D5/B6 макета). */
export type Chip = { key: "partner" | "agent" | "days" | "test"; label: string };
export function chipsOf(f: Filters, partnerName: string | null, agentLabel: string | null): Chip[] {
  const out: Chip[] = [];
  if (f.partner) out.push({ key: "partner", label: partnerName ?? f.partner });
  if (f.partner && f.agent) out.push({ key: "agent", label: agentLabel ?? `№${f.agent}` });
  if (f.days !== DEFAULT_DAYS) out.push({ key: "days", label: `${f.days} дней` });
  if (f.test) out.push({ key: "test", label: "с тестовыми" });
  return out;
}

/** «3 мин 40 с»; нет данных — «—». */
export function fmtSec(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s)) return "—";
  const v = Math.max(0, Math.round(s));
  return `${Math.floor(v / 60)} мин ${String(v % 60).padStart(2, "0")} с`;
}
/** Доля в процентах: «65 %» (с неразрывным пробелом); нет — «—». */
export const fmtPct = (v: number | null | undefined): string => (v === null || v === undefined ? "—" : `${String(Math.round(v)).replace("-", "−")} %`);
export const fmtNum = (n: number): string => n.toLocaleString("ru-RU").replace(/ /g, " ");

export const fmtDay = (iso: string): string => new Date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "short", timeZone: TZ }).replace(".", "");
export const fmtDayTime = (iso: string): string => new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: TZ }).replace(".", "");
export const fmtClock = (iso: string): string => new Date(iso).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: TZ });
/** Подпись дня для оси графика: число месяца из «ГГГГ-ММ-ДД». */
export const dayOfMonth = (d: string): string => String(Number(d.slice(8, 10)));

export const FUNNEL_NAME: Record<FunnelStep["key"], string> = { published: "Опубликовано", visited: "Открыли", viewed: "Смотрели", replaced: "Меняли мебель", shop: "Ушли в магазин" };

/** Плитка «Телефон · ПК · планшет, %»: доли от визитов с известным устройством; нет визитов — «—». */
export function deviceTile(d: DeviceShare): string {
  const total = d.mobile + d.desktop + d.tablet;
  if (total === 0) return "—";
  return [d.mobile, d.desktop, d.tablet].map((n) => Math.round((n / total) * 100)).join(" · ");
}

export type Tile = { key: "visits" | "repeat" | "median" | "devices"; label: string; value: string };
/** Четыре плитки: только числа (слова владельца 29.12). Визитов больше потолка — «20 000+» (честно: считали по первым). */
export function tilesOf(u: AdminUsage): Tile[] {
  const cap = u.truncated.visits, plus = cap ? "+" : "";
  return [
    { key: "visits", label: "Визитов", value: `${fmtNum(u.summary.visits)}${plus}` },
    { key: "repeat", label: "Повторных визитов", value: `${fmtNum(u.summary.repeatVisits)}${plus}` },
    { key: "median", label: "Активное время, медиана", value: fmtSec(u.summary.medianActiveSec) },
    { key: "devices", label: "Телефон · ПК · планшет, %", value: deviceTile(u.devices) },
  ];
}

/** Состояние экрана по ответу: пусто впервые (сбора ещё не было) / ничего не найдено фильтром / есть данные. Сбор не включали — нет ни ссылок, ни визитов, ни фильтров. */
export type Mode = "first-empty" | "nothing-found" | "data";
export function modeOf(u: AdminUsage, f: Filters): Mode {
  if (u.table.length > 0 || u.summary.links > 0) return "data";
  const filtered = f.partner !== "" || f.agent !== "" || f.days !== DEFAULT_DAYS || f.test;
  return filtered ? "nothing-found" : "first-empty";
}

/** Строка под таблицей: «Показаны все 48» / «Показаны 100 из 1 240». */
export function footOf(u: AdminUsage): string {
  const shown = u.table.length, all = shown + u.tableMore;
  return u.tableMore > 0 ? `Показаны ${fmtNum(shown)} из ${fmtNum(all)} · сначала с недавними визитами. Сузьте период или выберите компанию` : `Показаны все ${fmtNum(all)} · сначала с недавними визитами`;
}
/** «Показать 200» — только пока строк больше и мы ещё не просили максимум. */
export const canShowMore = (u: AdminUsage, f: Filters): boolean => u.tableMore > 0 && f.limit < PAGE_LIMITS.more;

export const DEVICE_NAME: Record<string, string> = { mobile: "телефон", tablet: "планшет", desktop: "ПК" };
export const deviceName = (d: string | null): string => (d ? DEVICE_NAME[d] ?? "—" : "—");

/** Строка ленты визита: [время, что сделал, подробность]. Название товара в контракте нет — показываем номер товара (зависимость от s4, макет). */
export function eventLine(e: CardEvent): { time: string; what: string; detail: string } {
  const room = e.roomKey ? e.roomKey : "";
  switch (e.kind) {
    case "room": return { time: fmtClock(e.at), what: "Комната", detail: room };
    case "view3d": return { time: fmtClock(e.at), what: "3D-прогулка", detail: room };
    case "photo": return { time: fmtClock(e.at), what: "Фото", detail: [room, e.n ? `кадр ${e.n}` : ""].filter(Boolean).join(", ") };
    case "product": return { time: fmtClock(e.at), what: "Товар", detail: e.itemId ? `№ ${e.itemId}` : "" };
    case "replace": return { time: fmtClock(e.at), what: "Заменил", detail: [e.from ? `№ ${e.from}` : "", e.itemId ? `№ ${e.itemId}` : ""].filter(Boolean).join(" → ") };
    case "shop": return { time: fmtClock(e.at), what: "Ушёл в магазин", detail: e.host ?? "" };
  }
}
/** Заголовок визита: «29 дек, 14:20 · телефон · активно 2 мин 30 с». */
export const visitHead = (v: CardVisit): string[] => [fmtDayTime(v.at), deviceName(v.device), v.activeSec === null ? "активное время не записано" : `активно ${fmtSec(v.activeSec)}`];
