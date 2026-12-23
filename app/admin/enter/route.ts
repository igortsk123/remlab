// Вход владельца: `/admin/enter?o=<ключ владельца>` → cookie → переход на «Партнёры» (ключ из адреса уходит).
// Не тот ключ — 404, как у любой несуществующей страницы. Ответ не кешируется и не отдаёт Referer.

import { ownerKeyMatches, ownerKeyParam } from "@/lib/trial/owner-key";
import { ADMIN_COOKIE, ADMIN_TTL_MS, signAdminToken } from "@/lib/admin/session";

export const dynamic = "force-dynamic";

const HEADERS = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" };

export async function GET(req: Request): Promise<Response> {
  const key = ownerKeyParam(req.url);
  const token = ownerKeyMatches(key) ? signAdminToken(Date.now()) : null;
  if (!token) return new Response("Not found", { status: 404, headers: HEADERS });
  const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
  const cookie = `${ADMIN_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${Math.floor(ADMIN_TTL_MS / 1000)}${secure}`;
  return new Response(null, { status: 303, headers: { ...HEADERS, Location: "/admin/partners", "Set-Cookie": cookie } });
}
