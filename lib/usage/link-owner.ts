// Принадлежность ссылки покупателю: ДВА разных вопроса (план Астры №087, T-20261231-astra-plan-lk, § 2.7 и «Источники истины»).
//   • автор      — кто эту ссылку сделал (сотрудник; менеджер старой отправки; человек, сделавший личную ссылку; неизвестно у старых заданий);
//   • получатель — чей отчёт её показывает (компания; или человек, если ссылка личная; или никто — тогда её видит только Админ).
// Автор и получатель не выводятся друг из друга: сотрудник уволился — ссылка остаётся в отчёте его компании; личная ссылка человека не попадает в отчёт компании.
// Чистая функция: базу не читает и ничего не пишет; данные ей даёт вызывающий (`trial_jobs`, `sends` + связь из `contracts/lk-send-binding.ts`).
// Правило 5 § 2.7: ссылки чужой компании не отдаём и по совпадению имени не присоединяем — решают только номера.

import { companyId as companySchema, staffId as staffSchema, type CompanyId, type ManagerId, type SendBinding, type SendRef, type StaffId } from "@/contracts/lk-send-binding";

/** Кто сделал ссылку. */
export type LinkAuthor =
  | { kind: "staff"; staffId: StaffId; companyId: CompanyId } //   сотрудник кабинета (`created_by_staff_id` или подтверждённая связь старой отправки)
  | { kind: "manager"; managerId: ManagerId; companyId: CompanyId } // менеджер старой отправки без подтверждённой связи с сотрудником
  | { kind: "person"; personId: string } //                        частное лицо, личная рекомендательная ссылка
  | { kind: "unknown" }; //                                       старые задания без автора

/** Чей отчёт показывает ссылку. */
export type LinkRecipient =
  | { kind: "company"; companyId: CompanyId }
  | { kind: "person"; personId: string }
  | { kind: "none" }; // владельца нет: ссылка видна только в Админе

/** Что известно о ссылке. Ровно один из трёх видов — по тому, откуда она взята. */
export type LinkSource =
  | { kind: "job"; companyId: string | null; createdByStaffId: number | string | null } // задание `trial_jobs` и его ссылка на тур
  | { kind: "send"; send: SendRef; binding: SendBinding | null } //                         старая отправка менеджера (`sends`) и её связь с сотрудником, если есть
  | { kind: "referral"; companyId: string | null; personId: string | null; createdByStaffId: number | string | null }; // личная рекомендательная ссылка

export type LinkWarning =
  | "binding_mismatch" //    связь отправки не про эту отправку/компанию/менеджера — не используем, автор остаётся менеджером
  | "bad_staff_id" //        номер сотрудника не похож на `partner_staff.id` — автор неизвестен
  | "staff_without_company"; // сотрудник указан, а компании у ссылки нет: чей это сотрудник — не знаем, автором не считаем

export type LinkOwner =
  | { ok: true; author: LinkAuthor; recipient: LinkRecipient; warnings: LinkWarning[] }
  | { ok: false; reason: "both_owners" | "empty_person" }; // у личной ссылки одновременно и компания, и человек / пустой номер человека

const UNKNOWN: LinkAuthor = { kind: "unknown" };

const parseCompany = (v: string | null): CompanyId | null => {
  if (v === null) return null;
  const r = companySchema.safeParse(v);
  return r.success ? r.data : null;
};

/** Автор-сотрудник из `created_by_staff_id` в компании `company`; без компании или с кривым номером — неизвестен, с причиной. */
function staffAuthor(raw: number | string | null, company: CompanyId | null): { author: LinkAuthor; warnings: LinkWarning[] } {
  if (raw === null) return { author: UNKNOWN, warnings: [] };
  const id = staffSchema.safeParse(String(raw));
  if (!id.success) return { author: UNKNOWN, warnings: ["bad_staff_id"] };
  if (!company) return { author: UNKNOWN, warnings: ["staff_without_company"] };
  return { author: { kind: "staff", staffId: id.data, companyId: company }, warnings: [] };
}

/** Связь годится, только если она именно про эту отправку, эту компанию и этого менеджера. */
const bindingFits = (send: SendRef, b: SendBinding): boolean => b.sendId === send.sendId && b.companyId === send.companyId && b.managerId === send.managerId;

export function resolveLinkOwner(src: LinkSource): LinkOwner {
  if (src.kind === "job") {
    const company = parseCompany(src.companyId);
    const { author, warnings } = staffAuthor(src.createdByStaffId, company);
    return { ok: true, author, recipient: company ? { kind: "company", companyId: company } : { kind: "none" }, warnings };
  }
  if (src.kind === "send") {
    const { send, binding } = src;
    const recipient: LinkRecipient = { kind: "company", companyId: send.companyId }; // отправка принадлежит компании независимо от того, привязан ли к ней сотрудник
    if (binding && bindingFits(send, binding)) return { ok: true, author: { kind: "staff", staffId: binding.staffId, companyId: send.companyId }, recipient, warnings: [] };
    return { ok: true, author: { kind: "manager", managerId: send.managerId, companyId: send.companyId }, recipient, warnings: binding ? ["binding_mismatch"] : [] };
  }
  // личная рекомендательная ссылка: либо компании, либо человека — не обоим сразу
  const company = parseCompany(src.companyId);
  const person = src.personId === null ? null : src.personId.trim();
  if (person === "") return { ok: false, reason: "empty_person" };
  if (company && person) return { ok: false, reason: "both_owners" };
  if (person) return { ok: true, author: { kind: "person", personId: person }, recipient: { kind: "person", personId: person }, warnings: [] };
  const { author, warnings } = staffAuthor(src.createdByStaffId, company);
  return { ok: true, author, recipient: company ? { kind: "company", companyId: company } : { kind: "none" }, warnings };
}

/** Кто смотрит отчёт. */
export type Viewer = { kind: "company"; companyId: string } | { kind: "person"; personId: string };

/** Попадает ли ссылка в ОТЧЁТ этого зрителя — решает только получатель, автор не важен. */
export function inRecipientReport(o: LinkOwner, v: Viewer): boolean {
  if (!o.ok) return false;
  const r = o.recipient;
  if (r.kind === "company") return v.kind === "company" && v.companyId === r.companyId;
  if (r.kind === "person") return v.kind === "person" && v.personId === r.personId;
  return false;
}

/** «Свои ссылки» сотрудника — решает только автор, и только в его же компании (тот же номер сотрудника в другой компании не совпадает). */
export function isOwnLinkOfStaff(o: LinkOwner, who: { staffId: string; companyId: string }): boolean {
  return o.ok && o.author.kind === "staff" && o.author.staffId === who.staffId && o.author.companyId === who.companyId;
}
