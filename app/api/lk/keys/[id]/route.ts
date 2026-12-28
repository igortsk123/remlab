// Отозвать ключ сайта (DELETE): с этой минуты он не принимается. Чужой, несуществующий и уже отозванный — одинаково 404.

import { gate, json } from "@/lib/lk/gate";
import { revokeKey } from "@/lib/lk/keys";

export const dynamic = "force-dynamic";

export async function DELETE(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await ctx.params;
  const g = await gate(req, "lk-key-revoke", 20, { role: "admin" });
  if (g instanceof Response) return g;
  return (await revokeKey(g.id, id, g.staffId)) ? json({ ok: true }) : json({ error: "not_found" }, 404);
}
