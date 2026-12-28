// «Компания» партнёра (Z139, макет z139/maket-1): реквизиты для счёта и УПД и сотрудники. Чистые функции — их зовут и окна в браузере, и сервер;
// сервер проверяет заново, экрану не верит. ИНН и название — как у счёта (`lib/lk/buyer.ts`), здесь добавлены ОГРН и адрес.

import { cleanBuyerName, digits, innValid } from "@/lib/lk/buyer";
import { indeksPoAdresu, regionPoAdresu } from "@/lib/partner/upd/regiony";

export type Company = { name: string; inn: string; kpp: string; ogrn: string; address: string };
export type CompanyError = "bad_name" | "bad_inn" | "bad_kpp" | "bad_ogrn" | "bad_address";

export const ADDRESS_MIN = 5;
export const ADDRESS_MAX = 300;
export const STAFF_NAME_MAX = 60;
/** Сколько человек может входить в кабинет одной компании (с остановленными). */
export const STAFF_MAX = 20;

// Z177 зона А: роль агента; таблица ролей и права — `lib/access/roles.ts` (здесь — то же множество для экранов «Компания»).
export type StaffRole = "admin" | "accountant" | "agent";
export const ROLE_LABEL: Record<StaffRole, string> = { admin: "Администратор", accountant: "Бухгалтер", agent: "Агент" };
export const isRole = (v: unknown): v is StaffRole => v === "admin" || v === "accountant" || v === "agent";

/** ОГРН: 13 цифр (организация: первые 12 по модулю 11) или 15 (ИП: первые 14 по модулю 13); последняя цифра — контрольная. */
export function ogrnValid(ogrn: string): boolean {
  if (!/^(\d{13}|\d{15})$/.test(ogrn)) return false;
  const mod = BigInt(ogrn.length === 13 ? 11 : 13);
  const check = Number((BigInt(ogrn.slice(0, -1)) % mod) % 10n);
  return check === Number(ogrn.slice(-1));
}

export const cleanAddress = (v: unknown): string | null => {
  if (typeof v !== "string") return null;
  const t = v.replace(/\s+/g, " ").trim();
  return t.length >= ADDRESS_MIN && t.length <= ADDRESS_MAX && !/[\u0000-\u001f\u007f<>]/.test(t) ? t : null;
};

export const cleanStaffName = (v: unknown): string | null | undefined => {
  if (v === undefined || v === null) return null;
  if (typeof v !== "string") return undefined;
  const t = v.replace(/\s+/g, " ").trim();
  if (t === "") return null;
  return t.length <= STAFF_NAME_MAX && !/[\u0000-\u001f\u007f<>]/.test(t) ? t : undefined;
};

/** Компания целиком или первая найденная ошибка (по порядку полей на экране). КПП — только у организации (ИНН из 10 цифр); ОГРН — 13 цифр у организации, 15 у ИП. */
export function checkCompany(raw: Partial<Record<keyof Company, unknown>> | null | undefined): { ok: true; company: Company } | { ok: false; error: CompanyError } {
  const name = cleanBuyerName(raw?.name);
  if (name === null) return { ok: false, error: "bad_name" };
  const inn = digits(raw?.inn);
  if (!innValid(inn)) return { ok: false, error: "bad_inn" };
  const kpp = digits(raw?.kpp);
  if (kpp !== "" && !(inn.length === 10 && /^\d{9}$/.test(kpp))) return { ok: false, error: "bad_kpp" };
  const ogrn = digits(raw?.ogrn);
  if (ogrn !== "" && !(ogrnValid(ogrn) && ogrn.length === (inn.length === 10 ? 13 : 15))) return { ok: false, error: "bad_ogrn" };
  const address = raw?.address === undefined || raw.address === "" ? "" : cleanAddress(raw.address);
  if (address === null) return { ok: false, error: "bad_address" };
  return { ok: true, company: { name, inn, kpp, ogrn, address } };
}

/** Чего не хватает для счёта и УПД (названия полей для подсказки на экране); пусто — всё заполнено. */
export function companyMissing(c: Partial<Company>): string[] {
  const out: string[] = [];
  if (!c.name) out.push("название");
  if (!c.inn) out.push("ИНН");
  if (c.inn && c.inn.length === 10 && !c.kpp) out.push("КПП");
  if (!c.ogrn) out.push("ОГРН");
  if (!c.address) out.push("юридический адрес");
  // Для УПД адрес идёт в файл по полям: индекс (6 цифр в начале) и регион (код ищется по названию) — иначе окно «УПД» в «Админ» откажет, а здесь было бы «всё заполнено».
  else if (!indeksPoAdresu(c.address)) out.push("индекс в начале адреса (6 цифр)");
  else if (!regionPoAdresu(c.address)) out.push("регион в адресе (например «Кемеровская область»)");
  return out;
}
