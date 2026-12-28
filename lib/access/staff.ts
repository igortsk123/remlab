// Постоянный код сотрудника (Z177 зона А; решения директора по spor, волна 1): выдаёт владелец в «Админ» ЛЮБОМУ сотруднику компании (`issuePermanentCodeFor`),
// отзывает владелец или администратор компании у своих (`revokePermanentCode`). Отзыв: код перестаёт подходить, все входы, открытые до этой минуты, закрываются
// (`partner_staff.sessions_after`, сверка — `lib/lk/auth.ts`); вход кодом из бота остаётся. Кнопки — зона Б, здесь только действие.

import { sql } from "drizzle-orm";
import { ACTOR_OWNER, accessEvent, lkStaffActor } from "@/lib/access/events";
import { issuePermanentCode } from "@/lib/lk/login-code";
import { rows } from "@/lib/trial/sql";

/** Сотрудник этой компании? (Чужой и несуществующий — одинаково нет.) */
async function staffOfPartner(partnerId: string, staffId: number): Promise<boolean> {
  if (!Number.isSafeInteger(staffId) || staffId < 1) return false;
  const [r] = await rows<{ n: number }>(sql`select 1 as n from partner_staff where id = ${staffId} and partner_id = ${partnerId}`);
  return Boolean(r);
}

/** Выдать (перевыдать) постоянный код сотруднику компании. Код — один раз, тому, кто выдаёт; не этой компании или нет ключа кодов — null. */
export async function issuePermanentCodeFor(partnerId: string, staffId: number): Promise<string | null> {
  if (!(await staffOfPartner(partnerId, staffId))) return null;
  return issuePermanentCode(staffId);
}

/** Кто отзывает: владелец («Админ») или администратор компании (его `staffId`). */
export type RevokeBy = "owner" | { staffId: number };

/** Отозвать постоянный код и закрыть открытые входы сотрудника. `had` — был ли код (повторный отзыв — ok, `had: false`). */
export async function revokePermanentCode(partnerId: string, staffId: number, by: RevokeBy): Promise<{ ok: true; had: boolean } | { ok: false; error: "not_found" }> {
  if (!(await staffOfPartner(partnerId, staffId))) return { ok: false, error: "not_found" };
  const [r] = await rows<{ had: boolean }>(sql`
    update partner_staff s set code_hash = null, code_set_at = null, sessions_after = now()
    from (select code_hash is not null as had from partner_staff where id = ${staffId}) b
    where s.id = ${staffId} and s.partner_id = ${partnerId} returning b.had`);
  const had = Boolean(r?.had);
  await accessEvent("perm_code.revoked", { partnerId, staffId, actor: by === "owner" ? ACTOR_OWNER : lkStaffActor(by.staffId), detail: { by: by === "owner" ? "owner" : { staffId: by.staffId }, had } });
  return { ok: true, had };
}
