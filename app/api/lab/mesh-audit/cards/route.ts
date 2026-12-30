import { NextResponse } from "next/server";
import { reviewerOk } from "@/lib/mesh-review/auth";
import { loadCards } from "@/lib/mesh-audit/repo-cards";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// GET ?s=<раздел|all>&f=<all|todo|bad>&p=N — карточки страницы «Проверка мешей» одним ответом (Z177-q33): карточка + решение о переделке +
// журнал «ок/брак» + версии комментария + адрес модели + счётчики разделов + партии 3D. Контракт — `lib/mesh-audit/cards-types.ts`.
// Только чтение; кука проверяющего (или админа на тест-сайте), как у остальных ручек /api/lab/mesh-audit. Записи — прежние ручки (marks, notes, decisions, seen).
export async function GET(req: Request): Promise<Response> {
  if (!(await reviewerOk())) return NextResponse.json({ error: "нет доступа" }, { status: 401 });
  const u = new URL(req.url).searchParams;
  const body = await loadCards({ s: u.get("s") ?? undefined, f: u.get("f") ?? undefined, p: u.get("p") ?? undefined });
  return NextResponse.json(body);
}
