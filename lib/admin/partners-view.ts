// Строка таблицы «Партнёры» (макет, кадр 8): статус, «хватит на», письмо при 15 % — чистые функции, без базы (тест `tests/unit/lk-admin-partners.test.ts`).

import { fmtDay } from "@/lib/admin/dates";
import PAKETY from "@/lib/partner-api/pakety.json";

// Порог — тот же файл, что у письма (`limit.ts`: LOW_SHARE); сам `limit.ts` сюда нельзя — он тянет базу, а этот файл уходит в браузер.
const LOW_SHARE: number = PAKETY.low_share;

export type PartnerStatus = "active" | "low" | "exhausted" | "stopped";

export const STATUS_LABEL: Record<PartnerStatus, string> = { active: "Активен", low: "Мало осталось", exhausted: "Пакет закончился", stopped: "Остановлен" };

/** Остановлен — всегда «Остановлен»; ноль — «Пакет закончился»; не больше 15 % последнего пополнения — «Мало осталось» (та же граница, что у письма: `crossedLow`). */
export function statusOf(stopped: boolean, remaining: number, lastTopup: number, share = LOW_SHARE): PartnerStatus {
  if (stopped) return "stopped";
  if (remaining <= 0) return "exhausted";
  if (lastTopup > 0 && remaining <= lastTopup * share) return "low";
  return "active";
}

/** «Хватит на»: остаток при темпе последних 14 дней. Нет остатка — прочерк; нет темпа (14 дней без расхода) — «нет данных»: срок не выдумываем. */
export function leftLabel(remaining: number, used14: number): string {
  if (remaining <= 0) return "—";
  if (used14 <= 0) return "нет данных";
  const days = remaining / (used14 / 14);
  if (days < 60) return `≈ ${Math.max(1, Math.round(days))} дн.`;
  const months = Math.round(days / 30);
  return months > 24 ? "больше 2 лет" : `≈ ${months} мес.`;
}

/** «Письмо»: выключено / отправлено «21 дек» (после последнего пополнения) / включено. Даты — как везде в кабинете: число и месяц словом. */
export function mailLabel(lowMail: boolean, sentAt: string | null): string {
  if (!lowMail) return "Выключено";
  return sentAt ? `Отправлено ${fmtDay(sentAt)}` : "Включено";
}

/** Число с неразрывными пробелами по тысячам: 1 000. */
export const num = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");

// ── Пакет партнёра (окно «Пакет партнёра» 8б и «Добавить партнёра» 8в) ──

export const MAX_SIZE = 100000;
/** Быстрые размеры в окне. */
export const QUICK_SIZES = [10, 100, 250, 500, 1000, 2000, 5000] as const;

/** Пакет партнёра в целом: тестовый, пока не было ни одной оплаты, потом платный (экран «Лимит»). */
export type PackKind = "test" | "paid";
export const KIND_LABEL: Record<PackKind, string> = { test: "тестовый", paid: "платный" };

/**
 * Вид пополнения — выбирает администратор ЯВНО, по размеру не угадываем (Z134, договор: тестов и бесплатных пакетов нет, кроме этих двух):
 * `paid` — оплачено (по счёту № … из кабинета или вне его), `test` — пробные до первой оплаты, `comp` — компенсация по претензии (бесплатная переделка).
 */
export type Vid = "paid" | "test" | "comp";
export const VIDY: readonly Vid[] = ["paid", "test", "comp"];
export const VID_LABEL: Record<Vid, string> = { paid: "Оплачено по счёту", test: "Тест", comp: "Компенсация по претензии" };
export const isVid = (v: unknown): v is Vid => typeof v === "string" && (VIDY as readonly string[]).includes(v);

/** Цена за штуку по лестнице КП для пакета в `qty` штук. ЕДИНСТВЕННОЕ правило цены: им пользуются кабинет (`quote`), окно «Админ» и журнал (`packPrice`). */
export function unitPrice(qty: number): number {
  const step = [...PAKETY.ot].sort((a, b) => a.ot - b.ot).filter((s) => s.ot <= qty).at(-1);
  return step ? step.rub : PAKETY.ot[0]!.rub;
}

/** Сколько останется, если поставить размер `size` при уже использованных `used`: размер − использовано. */
export const remainingAfter = (size: number, used: number): number => size - used;

/**
 * Что сделает сохранение пакета — то же, что считает сервер (`setPackage` в package.ts): в журнал идёт РАЗНИЦА «новый размер − выдано» одной строкой.
 * Цена платного — по объёму ЭТОГО добавляемого пакета (`delta`), а не по итогу и не по месяцу; тест и компенсация в объём не входят и цены не имеют.
 * Выбран счёт — цена из счёта. Окно показывает: «добавится N × цена = сумма».
 */
export function chargeOf(size: number, issued: number, vid: Vid, invoice?: { qty: number; unit: number }): { delta: number; vid: Vid; unit: number; sum: number } {
  const delta = Math.max(0, size - issued);
  const unit = vid !== "paid" || delta === 0 ? 0 : (invoice?.unit ?? unitPrice(delta));
  return { delta, vid, unit, sum: delta * unit };
}

/** Целое из поля ввода: только цифры (пробелы в тысячах можно), иначе null. */
export function parseSize(text: string): number | null {
  const t = text.replace(/[\s\u00a0]/g, "");
  if (!/^\d{1,7}$/.test(t)) return null;
  const n = Number(t);
  return n >= 1 && n <= MAX_SIZE ? n : null;
}
