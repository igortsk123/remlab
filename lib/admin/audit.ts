// Запись в журнал «Админ» `admin_audit_log` — ОДНА на весь код (Z130, находка 2): в каждой строке есть «кто сделал» (`actor`).
// Для администратора это маска телефона входа из подписанной cookie (`adminActorOfRequest`, `lib/admin/session.ts`: «+7 900 ***-**-67»), для вхождения — она же,
// для сотрудника кабинета — «кабинет: сотрудник N». Телефон целиком в журнал не попадает. Параметр `actor` обязателен: забыть его нельзя (typecheck),
// а тест `z130-dengi-audit-actor.test.ts` следит, что нигде нет голой вставки в `admin_audit_log` без этой колонки.

import { sql, type SQL } from "drizzle-orm";

export const auditInsert = (action: string, partnerId: string | null, detail: Record<string, unknown>, actor: string): SQL =>
  sql`insert into admin_audit_log (action, partner_id, detail, actor) values (${action}, ${partnerId}, ${JSON.stringify(detail)}::jsonb, ${actor})`;
