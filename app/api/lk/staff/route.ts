// Добавить сотрудника в компанию (Z139; Z177 — агент): POST `{ phone, name?, role: "admin" | "accountant" | "agent", canTry?, canApi? }` (флаги — только у агента; без них агент — /try да, API нет). Только администратор; сотрудник войдёт по своему номеру
// (код из бота). Ошибки: 400 `bad_phone|bad_name|bad_role`, 409 `phone_taken` (номер уже у этой или другой компании) и `too_many` (до 20 человек).

import { bodyOf, gate, json } from "@/lib/lk/gate";
import { companyData, addStaff, STAFF_STATUS as STATUS } from "@/lib/lk/company";
import { partnerOfRequest } from "@/lib/lk/auth";

export const dynamic = "force-dynamic";

export async function POST(req: Request): Promise<Response> {
  const b = await bodyOf(req);
  const g = await gate(req, "lk-staff", 30, { role: "admin" });
  if (g instanceof Response) return g;
  const r = await addStaff(g.id, { phone: b.phone, name: b.name, role: b.role, canTry: b.canTry, canApi: b.canApi }, g.staffId);
  if (!r.ok) return json({ error: r.error }, STATUS[r.error]);
  const p = await partnerOfRequest(req);
  const data = await companyData(g.id);
  return json({ ...data, meId: p?.staffId ?? null }, 201);
}
