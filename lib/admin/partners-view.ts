// Строка таблицы «Партнёры» (макет, кадр 8): статус, «хватит на», письмо при 15 % — чистые функции, без базы (тест `tests/unit/lk-admin-partners.test.ts`).

import PAKETY from "@/lib/partner-api/pakety.json";

// Порог — тот же файл, что у письма (`limit.ts`: LOW_SHARE); сам `limit.ts` сюда нельзя — он тянет базу, а этот файл уходит в браузер.
const LOW_SHARE: number = PAKETY.low_share;

export type PartnerStatus = "active" | "low" | "exhausted" | "stopped";

export const STATUS_LABEL: Record<PartnerStatus, string> = { active: "Активен", low: "Мало осталось", exhausted: "Лимит истёк", stopped: "Остановлен" };

/** Остановлен — всегда «Остановлен»; ноль — «Лимит истёк»; не больше 15 % последнего пополнения — «Мало осталось» (та же граница, что у письма: `crossedLow`). */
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

const dm = new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit", timeZone: "Europe/London" });

/** «Письмо при 15 %»: выключено / отправлено ДД.ММ (после последнего пополнения) / включено. */
export function mailLabel(lowMail: boolean, sentAt: string | null): string {
  if (!lowMail) return "Выключено";
  return sentAt ? `Отправлено ${dm.format(new Date(sentAt))}` : "Включено";
}

/** Число с неразрывными пробелами по тысячам: 1 000. */
export const num = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
