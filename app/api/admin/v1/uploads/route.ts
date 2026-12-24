import { publicOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { adminFlags, CSV_MAX, IP_Q_RE, isAdmin, LIST_MAX, listUploads, parseCursor, toCsv, type AdminRow } from "@/lib/trial/admin";
import { fail, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Админ: все загрузки (T-20261223-admin-klyuchi, план п. 2; договор с экраном ЛК — `remlab-logs/T-20261223-admin-klyuchi/kontrakt-ruchki.md`).
// `GET ?active=1&ip=…&limit=…&before=…` — JSON страницей; `format=csv` — то же для Excel (до 5000 строк). Не админ / нет `TRIAL_ADMIN_KEY_HASH` — 404.
export async function GET(req: Request): Promise<Response> {
  const limited = await guard(req, "admin");
  if (limited) return limited;
  if (!isAdmin(req.headers)) return fail(404, "not_found");
  const q = new URL(req.url).searchParams;
  const active = q.get("active");
  const ip = q.get("ip");
  const lim = q.get("limit");
  const before = q.get("before");
  const format = q.get("format");
  if ((active !== null && active !== "1" && active !== "0") || (ip !== null && !IP_Q_RE.test(ip)) || (format !== null && format !== "csv" && format !== "json")) {
    return fail(400, "bad_request");
  }
  const limit = lim === null ? 50 : Number(lim);
  if (!Number.isInteger(limit) || limit < 1 || limit > LIST_MAX) return fail(400, "bad_request");
  const cur = before === null ? null : parseCursor(before);
  if (before !== null && !cur) return fail(400, "bad_request");
  const base = { active: active === "1", ip };
  try {
    if (format === "csv") {
      const all: AdminRow[] = [];
      let at = cur;
      while (all.length < CSV_MAX) {
        const page = await listUploads({ ...base, limit: Math.min(LIST_MAX, CSV_MAX - all.length), before: at });
        all.push(...page.items);
        if (!page.next) break;
        at = parseCursor(page.next);
      }
      const day = new Date().toISOString().slice(0, 10);
      return new Response(toCsv(all, publicOrigin(req)), { status: 200, headers: {
        "Content-Type": "text/csv; charset=utf-8", "Cache-Control": "no-store", "Content-Disposition": `attachment; filename="zagruzki-${day}.csv"`,
      } });
    }
    const page = await listUploads({ ...base, limit, before: cur });
    return trialJson({ ...page, ...adminFlags() });
  } catch {
    return fail(500, "internal");
  }
}
