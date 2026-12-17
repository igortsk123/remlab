import { NextResponse } from "next/server";
import { reviewerOk } from "@/lib/mesh-review/auth";
import { readFoto } from "@/lib/trial/nekorrektnye-files";
import { poluchit } from "@/lib/trial/repo-nekorrektna";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// GET — лист-фото случая для служебной страницы (Z44 К14): путь берётся из записи и обязан лежать внутри тома заданий; тип — по первым байтам.
export async function GET(_req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await reviewerOk())) return NextResponse.json({ error: "нет доступа" }, { status: 401 });
  const { id } = await ctx.params;
  if (!ID_RE.test(id)) return NextResponse.json({ error: "не найдено" }, { status: 404 });
  const rec = await poluchit(id);
  const foto = rec ? await readFoto(rec.snimok.foto.path) : null;
  if (!foto) return NextResponse.json({ error: "не найдено" }, { status: 404 });
  return new Response(new Uint8Array(foto.bytes), { headers: { "Content-Type": foto.type, "Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex" } });
}
