import { NextResponse } from "next/server";

import { safeEqual } from "@/lib/safe-equal";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { flushPartnerMails } from "@/lib/partner-api/limit-mail";
import { flushPartnerWebhooks } from "@/lib/partner-api/webhook";
import { flushSignals } from "@/modules/sends/dispatch";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Таймер сигналов (план b2b-02): раз в минуту сводки выбора и повторы доставки. Зовёт systemd-таймер
// `remlab-signals` по сети remlab-net; снаружи Caddy отвечает 404, без INTERNAL_API_TOKEN — 403.
// Тот же таймер шлёт сообщения партнёрам API (вебхук `lib/partner-api/webhook.ts`, письма о лимите `limit-mail.ts`) — только при включённом API;
// их сбой не роняет сигналы.
export async function POST(req: Request): Promise<Response> {
  const token = process.env.INTERNAL_API_TOKEN;
  if (!token || !safeEqual(req.headers.get("x-internal-token") ?? "", token)) {
    return NextResponse.json({ ok: false }, { status: 403 });
  }
  const signals = await flushSignals();
  if (!partnerApiOn()) return NextResponse.json({ ok: true, ...signals });
  const err = (e: unknown) => ({ error: e instanceof Error ? e.message.slice(0, 200) : "error" });
  const partner = await flushPartnerWebhooks().catch(err);
  const partnerMail = await flushPartnerMails().catch(err);
  return NextResponse.json({ ok: true, ...signals, partner, partnerMail });
}
