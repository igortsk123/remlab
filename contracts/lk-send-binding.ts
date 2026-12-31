// Связь старых отправок («менеджер → ссылка покупателю», таблицы `managers` и `sends`) с сотрудником кабинета партнёра
// (`partner_staff`). План Астры №086 (T-20261231-astra-plan-lk, § 2.7): чистое описание данных и правил, БЕЗ чтения базы и записи.
//
// Главное правило § 2.7: «не смешивать номер сотрудника `partner_staff.id` с номером из `managers`». Четыре разных номера:
//   • сотрудник  — `partner_staff.id`, bigserial: только цифры, до 19 знаков (db/init/071-lk-login.sql);
//   • менеджер   — `managers.id`, text (db/init/014-sends.sql): формата нет, поэтому отдельного шаблона не вводим;
//   • компания   — `partners.id`, text (db/init/067-partner-api.sql);
//   • отправка   — `sends.id`, публичный токен 128 бит: ровно 22 знака base64url (`lib/token.ts`, TOKEN_RE).
// Каждый номер — свой «меченый» тип: передать номер сотрудника туда, где ждут отправку (и наоборот), компилятор не даст,
// а на границе (разбор строки из базы или запроса) схема это проверяет и по виду. Токен отправки 22 знака не может быть
// номером сотрудника (у bigint их не больше 19), так что перепутанные номера отсеиваются без обращения к базе.

import { z } from "zod";

import { TOKEN_RE } from "@/lib/token";

/** Номер сотрудника: `partner_staff.id` (bigserial) — положительное целое без ведущих нулей, до 19 цифр. */
export const staffId = z
  .string()
  .regex(/^[1-9][0-9]{0,18}$/, "staff id: положительное целое, до 19 цифр")
  .brand<"StaffId">();
export type StaffId = z.infer<typeof staffId>;

/** Номер менеджера: `managers.id` (text). Формат в базе не задан — требуем только непустую короткую строку без пробелов по краям. */
export const managerId = z
  .string()
  .min(1)
  .max(120)
  .refine((s) => s === s.trim(), "manager id: пробелы по краям")
  .brand<"ManagerId">();
export type ManagerId = z.infer<typeof managerId>;

/** Номер компании: `partners.id` (text). */
export const companyId = z
  .string()
  .min(1)
  .max(120)
  .refine((s) => s === s.trim(), "company id: пробелы по краям")
  .brand<"CompanyId">();
export type CompanyId = z.infer<typeof companyId>;

/** Номер отправки: `sends.id` — токен 22 знака base64url. */
export const sendId = z
  .string()
  .regex(TOKEN_RE, "send id: 22 знака base64url")
  .brand<"SendId">();
export type SendId = z.infer<typeof sendId>;

/** Откуда связь: подтверждена владельцем компании вручную или найдена по совпадению подтверждённого контакта. */
export const bindingSource = z.enum(["owner_confirmed", "contact_confirmed"]);
export type BindingSource = z.infer<typeof bindingSource>;

/** Запись связи «отправка ↔ сотрудник». Одна отправка — не больше одной связи. Данных покупателя здесь нет. */
export const sendBinding = z
  .object({
    sendId,
    companyId,
    managerId,
    staffId,
    source: bindingSource,
  })
  .strict();
export type SendBinding = z.infer<typeof sendBinding>;

/** То, что нужно знать о старой отправке: её номер, чья она (компания) и какой менеджер её создал — всё из таблицы `sends`. */
export type SendRef = { sendId: SendId; companyId: CompanyId; managerId: ManagerId };

/** То, что нужно знать о сотруднике: номер, компания и признак «активен» — из `partner_staff`. */
export type StaffRef = { staffId: StaffId; companyId: CompanyId; active: boolean };

export type AttachReason =
  | "staff_inactive" // сотрудник остановлен — новые ссылки к нему не привязываем
  | "company_mismatch" // отправка и сотрудник из разных компаний: чужие ссылки не отдаём (правило 5 § 2.7)
  | "ids_collide" // номер сотрудника совпал с номером менеджера строка в строку: значит, их перепутали
  | "bound_to_other_staff"; // отправка уже привязана к другому сотруднику: молча не перепривязываем

export type AttachPlan =
  | { action: "create"; binding: SendBinding }
  | { action: "noop"; binding: SendBinding } // повторное присоединение: тот же результат, дубликата нет (правило 4 § 2.7)
  | { action: "reject"; reason: AttachReason };

/**
 * Что делать при присоединении старой отправки к сотруднику. Чистая функция: решение возвращает, записывает вызывающий.
 * `existing` — уже сохранённая связь этой отправки (или null).
 */
export function planAttach(input: { send: SendRef; staff: StaffRef; source: BindingSource; existing: SendBinding | null }): AttachPlan {
  const { send, staff, source, existing } = input;
  if (String(staff.staffId) === String(send.managerId)) return { action: "reject", reason: "ids_collide" };
  if (send.companyId !== staff.companyId) return { action: "reject", reason: "company_mismatch" };
  if (existing) {
    if (existing.sendId !== send.sendId) return { action: "reject", reason: "ids_collide" };
    if (existing.staffId !== staff.staffId) return { action: "reject", reason: "bound_to_other_staff" };
    return { action: "noop", binding: existing };
  }
  if (!staff.active) return { action: "reject", reason: "staff_inactive" };
  return {
    action: "create",
    binding: { sendId: send.sendId, companyId: send.companyId, managerId: send.managerId, staffId: staff.staffId, source },
  };
}
