// Чертёж своего готового задания для кабинета: та же геометрия и тот же SVG, что у `GET /api/partner/v1/plans/{id}/vector` (`lib/partner-api/vector.ts`).
// Готово = статус `done`, не снято партнёром и срок результата не вышел (после срока и снятия результата уже нет — как в списке «Заданий»).

import { sql } from "drizzle-orm";
import { floorplanResult } from "@/contracts/trial";
import type { PartnerVector } from "@/contracts/partner-api";
import { partnerVectorOf, vectorSvg } from "@/lib/partner-api/vector";
import { jsonOf, rows } from "@/lib/trial/sql";

export type CabinetVector = { json: PartnerVector; svg: string };

export async function cabinetVector(partnerId: string, id: string): Promise<CabinetVector | "not_found" | "not_ready" | "broken"> {
  const [j] = await rows<{ id: string; partner_ref: string; status: string; result_version: number; result: unknown; live: boolean }>(sql`
    select id, partner_ref, status, result_version, result,
      (status = 'done' and partner_revoked_at is null and result_expires_at > now() and result is not null) as live
    from trial_jobs where id = ${id} and partner_id = ${partnerId}`);
  if (!j) return "not_found";
  if (!j.live) return "not_ready";
  const parsed = floorplanResult.safeParse(jsonOf(j.result));
  if (!parsed.success) return "broken";
  const v = partnerVectorOf(j.id, j.partner_ref, j.result_version, parsed.data);
  return { json: v, svg: vectorSvg(v) };
}
