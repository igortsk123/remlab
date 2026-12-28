// Скачать счёт на оплату (PDF) — только свой: чужой или несуществующий номер — 404, нет сессии — 401. Файл отдаётся готовым, как был выставлен.

import { NextResponse } from "next/server";
import { gate } from "@/lib/lk/gate";
import { invoiceOf } from "@/lib/lk/limit";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const g = await gate(req, "lk-limit-invoice", 60, { perm: "finance.view", readStopped: true });   // Р2: остановленная компания читает; a6 C15: деньги — только с правом finance.view (агенту нет)
  if (g instanceof Response) return g;
  const p = { id: g.id };
  const { id } = await ctx.params;
  const inv = /^\d{1,12}$/.test(id) ? await invoiceOf(p.id, Number(id)) : null;
  if (!inv) return NextResponse.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
  const ascii = inv.nomer.replace(/[^A-Za-z0-9_-]+/g, "-");
  const nice = encodeURIComponent(`Счёт № ${inv.nomer}.pdf`);
  return new Response(new Uint8Array(inv.pdf), {
    headers: {
      ...NO_STORE,
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="schet-${ascii}.pdf"; filename*=UTF-8''${nice}`,
      "Content-Length": String(inv.pdf.length),
    },
  });
}
