// «История» партнёра (макет r7 № 4): что куплено, списано и возвращено по его пакету, с остатком после каждой строки.
// GET `?filter=all|buy|use|refund&month=ГГГГ-ММ&limit=N`; `?format=csv` — выгрузка для Excel. Только своё (по сессии); нет сессии — 401.
// Кто и откуда сделал строку (`who`, `basis`) партнёру не отдаётся.

import { NextResponse } from "next/server";
import { gate } from "@/lib/lk/gate";
import { ledgerOf } from "@/lib/lk/ledger";
import { PAGE_MAX, ledgerCsv, parseLedgerQuery } from "@/lib/lk/ledger-view";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(req: Request): Promise<Response> {
  const g = await gate(req, "lk-istoriya", 120, { perm: "finance.view", readStopped: true });   // Р2: остановленная компания читает; a6 C15: деньги — только с правом finance.view (агенту нет)
  if (g instanceof Response) return g;
  const p = { id: g.id };
  const url = new URL(req.url);
  const q = parseLedgerQuery(url.searchParams);
  if (url.searchParams.get("format") === "csv") {
    const l = await ledgerOf(p.id, { ...q, limit: PAGE_MAX });
    const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Moscow" }).format(new Date());
    return new Response(ledgerCsv(l.rows.map((r) => ({ ...r, who: "", basis: "" })), false), {
      headers: { ...NO_STORE, "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="istoriya-${day}.csv"` },
    });
  }
  const l = await ledgerOf(p.id, q);
  return NextResponse.json({ ...l, rows: l.rows.map((r) => ({ ...r, who: "", basis: "" })) }, { headers: NO_STORE });
}
