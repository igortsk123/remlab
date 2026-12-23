import { NextResponse } from "next/server";

import { safeEqual } from "@/lib/safe-equal";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { flushPartnerWebhooks } from "@/lib/partner-api/webhook";
import { flushSignals } from "@/modules/sends/dispatch";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Таймер сигналов (план b2b-02): раз в минуту сводки выбора и повторы доставки. Зовёт systemd-таймер
// `remlab-signals` по сети remlab-net; снаружи Caddy отвечает 404, без INTERNAL_API_TOKEN — 403.
// Тот же таймер шлёт сообщения партнёрам API (вебхук, `lib/partner-api/webhook.ts`) — только при включённом API; сбой их не роняет сигналы.
export async function POST(req: Request): Promise<Response> {
  const token = process.env.INTERNAL_API_TOKEN;
  if (!token || !safeEqual(req.headers.get("x-internal-token") ?? "", token)) {
    return NextResponse.json({ ok: false }, { status: 403 });
  }
  const signals = await flushSignals();
  if (!partnerApiOn()) return NextResponse.json({ ok: true, ...signals });
  const partner = await flushPartnerWebhooks().catch((e: unknown) => ({ error: e instanceof Error ? e.message.slice(0, 200) : "error" }));
  return NextResponse.json({ ok: true, ...signals, partner });
}
