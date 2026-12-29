// Данные покупателя для счёта (правка 6 владельца): проверка названия, ИНН (по контрольным цифрам) и КПП. Чистые функции — их зовут и окно в браузере,
// и сервер; сервер проверяет заново, экрану не верит.

export type Buyer = { name: string; inn: string; kpp: string };
export type BuyerError = "bad_name" | "bad_inn" | "bad_kpp";

export const NAME_MAX = 150;

/** ИНН: 10 цифр (организация) или 12 (ИП, самозанятый); контрольные цифры — по порядку ФНС. */
export function innValid(inn: string): boolean {
  if (!/^(\d{10}|\d{12})$/.test(inn)) return false;
  const d = [...inn].map(Number);
  const check = (w: number[]) => (w.reduce((s, k, i) => s + k * d[i]!, 0) % 11) % 10;
  if (d.length === 10) return check([2, 4, 10, 3, 5, 9, 4, 6, 8]) === d[9];
  return check([7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) === d[10] && check([3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) === d[11];
}

/** Что ввели в поле → чистое значение: пробелы и неразрывные пробелы в номерах не мешают. */
export const digits = (s: unknown): string => (typeof s === "string" ? s.replace(/[\s\u00a0]/g, "") : "");

/** Название: 2–150 знаков, без управляющих символов, угловых скобок и эмодзи (шрифт счёта их не рисует); кавычки и «ИП» — как ввели. */
export function cleanBuyerName(v: unknown): string | null {
  if (typeof v !== "string") return null;
  const t = v.replace(/\s+/g, " ").trim();
  return t.length >= 2 && t.length <= NAME_MAX && !/[\u0000-\u001f\u007f<>]/.test(t) && !/[\p{Extended_Pictographic}\u200d\ufe0f]/u.test(t) ? t : null;
}

/** Покупатель целиком или первая найденная ошибка (по порядку полей на экране). КПП — только у организации (ИНН из 10 цифр), необязателен. */
export function checkBuyer(raw: { name?: unknown; inn?: unknown; kpp?: unknown } | null | undefined): { ok: true; buyer: Buyer } | { ok: false; error: BuyerError } {
  const name = cleanBuyerName(raw?.name);
  if (name === null) return { ok: false, error: "bad_name" };
  const inn = digits(raw?.inn);
  if (!innValid(inn)) return { ok: false, error: "bad_inn" };
  const kpp = digits(raw?.kpp);
  if (kpp !== "" && !(inn.length === 10 && /^\d{9}$/.test(kpp))) return { ok: false, error: "bad_kpp" };
  return { ok: true, buyer: { name, inn, kpp } };
}
