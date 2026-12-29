// «Начисления» партнёра в «Админ» (макет r7 № 5): GET — остаток, куплено, ждёт оплаты, счета к зачёту и журнал с остатком после каждой строки
// (`?filter=all|buy|use|refund&month=ГГГГ-ММ&limit=N`; `?format=csv` — выгрузка для Excel). POST `{ action: "paid", invoiceId, paidOn, payNo }` — «Оплата пришла»;
// `{ action: "adjust", qty, reason }` — «Корректировка». Только владелец, вошедший в «Админ»; иначе «нет такой» (404).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { foreignOrigin } from "@/lib/http/origin";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";
import { addAdjust, markPaid, summaryOf } from "@/lib/admin/nachisleniya";
import { nachFail } from "@/lib/admin/nachisleniya-http";
import { ledgerOf } from "@/lib/lk/ledger";
import { PAGE_MAX, ledgerCsv, parseLedgerQuery } from "@/lib/lk/ledger-view";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ id: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, new URL(req.url).searchParams.get("format") === "csv" ? "adminExport" : "admin");
  if (limited) return limited;
  const id = (await params).id;
  try {
    const sum = await summaryOf(id);
    if (!sum) return Response.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
    const url = new URL(req.url);
    const query = parseLedgerQuery(url.searchParams);
    if (url.searchParams.get("format") === "csv") {
      const l = await ledgerOf(id, { ...query, limit: PAGE_MAX });
      const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Moscow" }).format(new Date());
      return new Response(ledgerCsv(l.rows, true), {
        headers: { ...NO_STORE, "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="nachisleniya-${id}-${day}.csv"` },
      });
    }
    return Response.json({ summary: sum, ledger: await ledgerOf(id, query) }, { headers: NO_STORE });
  } catch {
    return serverError();
  }
}

export async function POST(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_state" }, { status: 400, headers: NO_STORE });
  const id = (await params).id;
  try {
    if (b.action === "paid") {
      const r = await markPaid(id, b.invoiceId, b.paidOn, b.payNo, adminActorOfRequest(req));
      return r.ok ? Response.json(r, { headers: NO_STORE }) : nachFail(r);
    }
    if (b.action === "adjust") {
      const r = await addAdjust(id, b.qty, b.reason, adminActorOfRequest(req), b.key);
      return r.ok ? Response.json(r, { headers: NO_STORE }) : nachFail(r);
    }
    return Response.json({ error: "bad_state" }, { status: 400, headers: NO_STORE });
  } catch {
    return serverError();
  }
}
