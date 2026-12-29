// «Админ → Счета»: скачать счёт на оплату (PDF) любого партнёра — после «Выставить счёт» и из списка (Z177-n49). Только владелец, вошедший в «Админ»; иначе 404.
// Файл отдаётся готовым, как был выставлен (тот же, что у партнёра в «Лимит → Скачать счёт»).

import { isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { adminInvoicePdf } from "@/lib/lk/limit";

export const dynamic = "force-dynamic";

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const { id } = await ctx.params;
  try {
    const inv = /^\d{1,12}$/.test(id) ? await adminInvoicePdf(Number(id)) : null;
    if (!inv) return notFound();
    const ascii = inv.nomer.replace(/[^A-Za-z0-9_-]+/g, "-");
    const nice = encodeURIComponent(`Счёт № ${inv.nomer}.pdf`);
    return new Response(new Uint8Array(inv.pdf), {
      headers: {
        ...NO_STORE,
        "Content-Type": "application/pdf",
        "Content-Disposition": `attachment; filename="schet-${ascii}.pdf"; filename*=UTF-8''${nice}`,
        "Content-Length": String(inv.pdf.length),
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return serverError();
  }
}
