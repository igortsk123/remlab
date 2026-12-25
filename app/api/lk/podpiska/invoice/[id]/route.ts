// Скачать счёт подписки (PDF) — только свой: чужой или несуществующий номер — 404, нет сессии — 401. Файл отдаётся готовым, как был выставлен.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";
import { subInvoicePdf } from "@/lib/subscription/repo";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const { id } = await ctx.params;
  const inv = /^\d{1,12}$/.test(id) ? await subInvoicePdf(p.id, Number(id)) : null;
  if (!inv) return NextResponse.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
  const ascii = inv.no.replace(/[^A-Za-z0-9_-]+/g, "-");
  const nice = encodeURIComponent(`Счёт № ${inv.no}.pdf`);
  return new Response(new Uint8Array(inv.pdf), {
    headers: {
      ...NO_STORE,
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="schet-${ascii}.pdf"; filename*=UTF-8''${nice}`,
      "Content-Length": String(inv.pdf.length),
    },
  });
}
