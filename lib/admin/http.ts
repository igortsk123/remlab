// Общее для ручек «Админ»: заголовки, тело JSON, ответ на ошибку пакета. Вход — только владелец (`isAdminRequest`), иначе 404.

import type { Fail } from "@/lib/admin/package";

export const NO_STORE = { "Cache-Control": "no-store" };

export const notFound = (): Response => new Response("Not found", { status: 404, headers: NO_STORE });

export async function readJson(req: Request): Promise<Record<string, unknown> | null> {
  try {
    const v: unknown = await req.json();
    return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

const STATUS: Record<Fail["error"], number> = { not_found: 404, bad_size: 400, bad_name: 400, bad_email: 400, below_issued: 409, name_taken: 409, bad_phone: 400, phone_taken: 409 };

export const failResponse = (f: Fail): Response => Response.json({ error: f.error, ...(f.issued !== undefined ? { issued: f.issued } : {}) }, { status: STATUS[f.error], headers: NO_STORE });

export const serverError = (): Response => Response.json({ error: "server" }, { status: 500, headers: NO_STORE });
