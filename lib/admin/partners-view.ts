// Строка таблицы «Партнёры» (макет, кадр 8): статус, «хватит на», письмо при 15 % — чистые функции, без базы (тест `tests/unit/lk-admin-partners.test.ts`).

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

/** «Хватит на»: остаток при темпе последних 14 дней. Нет темпа или нет остатка — прочерк, не выдумываем срок. */
export function leftLabel(remaining: number, used14: number): string {
  if (remaining <= 0 || used14 <= 0) return "—";
  const days = remaining / (used14 / 14);
  if (days < 60) return `≈ ${Math.max(1, Math.round(days))} дн.`;
  const months = Math.round(days / 30);
  return months > 24 ? "больше 2 лет" : `≈ ${months} мес.`;
}

const dm = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Europe/London" });

/** «Письмо»: выключено / отправлено «21 дек» (после последнего пополнения) / включено. Даты — как везде в кабинете: число и месяц словом. */
export function mailLabel(lowMail: boolean, sentAt: string | null): string {
  if (!lowMail) return "Выключено";
  return sentAt ? `Отправлено ${dm.format(new Date(sentAt)).replace(".", "")}` : "Включено";
}

/** Число с неразрывными пробелами по тысячам: 1 000. */
export const num = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");

// ── Пакет партнёра (окно «Пакет партнёра» 8б и «Добавить партнёра» 8в) ──

/** От стольки планировок пакет считается платным (кадр: «От 100 планировок пакет считается платным, до 100 — тестовым»). */
export const PAID_FROM = 100;
export const MAX_SIZE = 100000;
/** Быстрые размеры в окне. */
export const QUICK_SIZES = [10, 100, 250, 500, 1000, 2000, 5000] as const;

export type PackKind = "test" | "paid";
export const packKind = (size: number): PackKind => (size >= PAID_FROM ? "paid" : "test");
export const KIND_LABEL: Record<PackKind, string> = { test: "тестовый", paid: "платный" };

/** Цена за штуку по лестнице КП (тот же файл, что у `packPrice` в limit.ts; тест следит, чтобы совпадали). */
export function unitPrice(size: number): number {
  const step = [...PAKETY.ot].sort((a, b) => a.ot - b.ot).filter((s) => s.ot <= size).at(-1);
  return step ? step.rub : PAKETY.ot[0]!.rub;
}

/** Сколько останется, если поставить размер `size` при уже использованных `used`: размер − использовано. */
export const remainingAfter = (size: number, used: number): number => size - used;

/**
 * Что сделает сохранение пакета — то же, что считает сервер (`setPackage` в package.ts): в журнал идёт РАЗНИЦА «новый размер − выдано»,
 * цена за штуку — ступень КП для нового размера целиком. Окно показывает именно это: «добавится N × цена = сумма».
 */
export function chargeOf(size: number, issued: number, invoiceUnit?: number): { delta: number; kind: PackKind; unit: number; sum: number } {
  const delta = Math.max(0, size - issued);
  // Выставлен счёт партнёру (месячная сетка): прибавка — платная по цене счёта, даже если пакет меньше 100
  const billed = invoiceUnit !== undefined && delta > 0;
  const kind = billed ? "paid" : packKind(size);
  const unit = billed ? invoiceUnit : unitPrice(size);
  return { delta, kind, unit, sum: kind === "paid" ? delta * unit : 0 };
}

/** Целое из поля ввода: только цифры (пробелы в тысячах можно), иначе null. */
export function parseSize(text: string): number | null {
  const t = text.replace(/[\s\u00a0]/g, "");
  if (!/^\d{1,7}$/.test(t)) return null;
  const n = Number(t);
  return n >= 1 && n <= MAX_SIZE ? n : null;
}
