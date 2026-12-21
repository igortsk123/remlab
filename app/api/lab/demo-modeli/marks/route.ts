import { NextResponse } from "next/server";
import { originOk, reviewerOk } from "@/lib/mesh-review/auth";
import { badItems, MarkBody, PAGE_RE, setMark } from "@/lib/demo-modeli/marks";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// «Брак» владельца на страницах «демо моделей» (Z98, TG 3780–3785). Доступ — кука владельца, как у /lab/mesh-audit (fail-closed: нет куки — 401).
// GET ?page=<имя> — какие товары страницы в браке (страница рисует кнопки после загрузки: отметка видна после перезагрузки).
// POST {page, item, bad} — записать желаемое состояние; повтор того же — тот же ответ.
export async function GET(req: Request): Promise<Response> {
  if (!(await reviewerOk())) return NextResponse.json({ error: "нет доступа" }, { status: 401 });
  const page = new URL(req.url).searchParams.get("page") ?? "";
  if (!PAGE_RE.test(page)) return NextResponse.json({ error: "неверный запрос" }, { status: 400 });
  return NextResponse.json({ page, bad: await badItems(page) }, { headers: { "cache-control": "no-store" } });
}

export async function POST(req: Request): Promise<Response> {
  if (!(await reviewerOk())) return NextResponse.json({ error: "нет доступа" }, { status: 401 });
  if (!(await originOk())) return NextResponse.json({ error: "bad origin" }, { status: 403 });
  const body = MarkBody.safeParse(await req.json().catch(() => null));
  if (!body.success) return NextResponse.json({ error: "неверный запрос" }, { status: 400 });
  await setMark(body.data);
  return NextResponse.json({ ok: true, item: body.data.item, bad: body.data.bad });
}
