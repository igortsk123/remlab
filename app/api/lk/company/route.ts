// Компания партнёра (Z139): GET — реквизиты, чего не хватает для счёта и УПД, сотрудники (телефон, имя, роль, последний вход; «вы» — по `meId`);
// POST `{ name, inn, kpp, ogrn, address }` — сохранить реквизиты целиком. Только администратор компании (бухгалтер — 403 `forbidden_role`);
// нет сессии — 401; чужой Origin — 403. Ошибки полей — 400 `bad_name|bad_inn|bad_kpp|bad_ogrn|bad_address`.

import { bodyOf, gate, json } from "@/lib/lk/gate";
import { partnerOfRequest } from "@/lib/lk/auth";
import { companyData, saveCompany } from "@/lib/lk/company";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req, Date.now(), true);   // Р2: остановленная компания читает (200)
  if (!p) return json({ error: "unauthorized" }, 401);
  if (p.role !== "admin") return json({ error: "forbidden_role" }, 403);
  const data = await companyData(p.id);
  return data ? json({ ...data, meId: p.staffId }) : json({ error: "unauthorized" }, 401);
}

export async function POST(req: Request): Promise<Response> {
  const b = await bodyOf(req);
  const g = await gate(req, "lk-company", 30, { role: "admin" });
  if (g instanceof Response) return g;
  const r = await saveCompany(g.id, { name: b.name, inn: b.inn, kpp: b.kpp, ogrn: b.ogrn, address: b.address }, g.staffId);
  if (!r.ok) return json({ error: r.error }, r.error === "not_found" ? 401 : 400);
  const p = await partnerOfRequest(req, Date.now(), true);   // Р2: остановленная компания читает (200)
  return json({ ...r.data, meId: p?.staffId ?? null });
}
