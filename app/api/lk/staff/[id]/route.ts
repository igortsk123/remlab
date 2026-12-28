// Изменить сотрудника компании (Z139; Z177 — флаги агента): POST `{ role?, active?, name?, canTry?, canApi? }` — сменить роль, остановить вход (`active: false`) или вернуть (`true`), поправить имя.
// Только администратор. Себя остановить нельзя (409 `self`), последнего действующего администратора остановить или понизить нельзя (409 `last_admin`);
// чужого сотрудника (другой компании) нет — 404.

import { bodyOf, gate, json } from "@/lib/lk/gate";
import { partnerOfRequest } from "@/lib/lk/auth";
import { changeStaff, companyData, STAFF_STATUS as STATUS } from "@/lib/lk/company";

export const dynamic = "force-dynamic";

export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }): Promise<Response> {
  const b = await bodyOf(req);
  const g = await gate(req, "lk-staff", 60, { role: "admin" });
  if (g instanceof Response) return g;
  const sid = Number((await params).id);
  const me = await partnerOfRequest(req);
  if (!me || !Number.isSafeInteger(sid) || sid < 1) return json({ error: "not_found" }, 404);
  const r = await changeStaff(g.id, sid, me.staffId, { role: b.role, active: b.active, name: b.name, canTry: b.canTry, canApi: b.canApi });
  if (!r.ok) return json({ error: r.error }, STATUS[r.error]);
  return json({ ...(await companyData(g.id)), meId: me.staffId });
}
