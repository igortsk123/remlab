// Отозвать постоянный код сотрудника своей компании (Z177 зона А; решение директора: выдаёт владелец в «Админ», администратор компании — только отзывает у своих).
// POST без тела. Код перестаёт подходить, открытые входы сотрудника закрываются (`lib/access/staff.ts:revokePermanentCode`); вход кодом из бота остаётся.
// Только администратор компании (`staff.manage`): иначе 403 `forbidden_perm`; чужой или несуществующий сотрудник — 404. Ответ — `{ ok: true, had }` (был ли код).

import { requirePerm } from "@/lib/access/guard";
import { revokePermanentCode } from "@/lib/access/staff";
import { json } from "@/lib/lk/gate";

export const dynamic = "force-dynamic";

export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }): Promise<Response> {
  const a = await requirePerm(req, "staff.manage", { rate: ["lk-staff-code", 30] });
  if (a instanceof Response) return a;
  const sid = Number((await params).id);
  if (!Number.isSafeInteger(sid) || sid < 1) return json({ error: "not_found" }, 404);
  const r = await revokePermanentCode(a.partnerId, sid, { staffId: a.staffId! });
  return r.ok ? json({ ok: true, had: r.had }) : json({ error: r.error }, 404);
}
