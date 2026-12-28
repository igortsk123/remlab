import { NextResponse } from "next/server";

import { isLiveCheck } from "@/lib/http/live-check";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { readLimited } from "@/lib/trial/http";
import { buyerIn, recordBuyer } from "@/lib/usage/buyer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// События покупателя тура (Z177, зона З): маяк `components/usage/beacon.js` со страницы тура. Анонимно: ни IP, ни User-Agent не пишем (из заголовка —
// только класс устройства). Ответ на любое принятое тело — пустой 204, чтобы не подсказывать, есть ли такое задание и включён ли сбор.
// Частота — пресет `pageEvent` (120 запросов / 10 мин на адрес; пульс 60 с его не исчерпывает).
export async function POST(req: Request): Promise<Response> {
  const limited = await guard(req, "pageEvent");
  if (limited) return limited;
  if (foreignOrigin(req)) return new Response(null, { status: 403 }); // чужой сайт — не пишем
  const raw = await readLimited(req, 2048);
  if (raw === null) return new NextResponse(null, { status: 413 });
  let body: unknown = null;
  try { body = JSON.parse(raw); } catch { /* разбор ниже вернёт 400 */ }
  const parsed = buyerIn.safeParse(body);
  if (!parsed.success) return new NextResponse(null, { status: 400 });
  if (isLiveCheck(req.headers)) return new NextResponse(null, { status: 204 }); // живая проверка — тот же ответ, без записи
  try {
    await recordBuyer(parsed.data, req.headers.get("user-agent"));
  } catch {
    // статистика не должна ломать страницу покупателя
  }
  return new NextResponse(null, { status: 204 });
}
