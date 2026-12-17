import { NextResponse } from "next/server";
import { z } from "zod";
import { originOk, reviewerOk } from "@/lib/mesh-review/auth";
import { poluchit, razobrat } from "@/lib/trial/repo-nekorrektna";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const Body = z.object({ note: z.string().max(2000) }).strict();

// POST — «Разобрано» + заметка владельца (Z44 К14). Доступ — кука владельца, как у /lab/mesh-audit; повтор по уже разобранному случаю не меняет заметку.
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await reviewerOk())) return NextResponse.json({ error: "нет доступа" }, { status: 401 });
  if (!(await originOk())) return NextResponse.json({ error: "bad origin" }, { status: 403 });
  const { id } = await ctx.params;
  if (!ID_RE.test(id)) return NextResponse.json({ error: "не найдено" }, { status: 404 });
  const body = Body.safeParse(await req.json().catch(() => null));
  if (!body.success) return NextResponse.json({ error: "неверный запрос" }, { status: 400 });
  const rec = await poluchit(id);
  if (!rec) return NextResponse.json({ error: "не найдено" }, { status: 404 });
  if (rec.status === "razobrana") return NextResponse.json({ ok: true, repeated: true });
  await razobrat(id, body.data.note.trim());
  return NextResponse.json({ ok: true, repeated: false });
}
