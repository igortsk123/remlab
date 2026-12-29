import { NextResponse } from "next/server";

import { safeEqual } from "@/lib/safe-equal";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { settleAll } from "@/lib/partner-api/limit";
import { flushPartnerMails } from "@/lib/partner-api/limit-mail";
import { burnAll } from "@/lib/partner-api/srok";
import { flushSrokMails } from "@/lib/partner-api/srok-mail";
import { flushTourMails } from "@/lib/partner-api/tour-mail";
import { flushPartnerWebhooks } from "@/lib/partner-api/webhook";
import { runSubscriptions } from "@/lib/subscription/repo";
import { flushReadAlarms } from "@/lib/trial/read-alarms";
import { flushSignals } from "@/modules/sends/dispatch";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Таймер сигналов (план b2b-02): раз в минуту сводки выбора и повторы доставки. Зовёт systemd-таймер
// `remlab-signals` по сети remlab-net; снаружи Caddy отвечает 404, без INTERNAL_API_TOKEN — 403.
// Тот же таймер шлёт сообщения партнёрам API (вебхук `lib/partner-api/webhook.ts`, письма о лимите `limit-mail.ts`) — только при включённом API;
// их сбой не роняет сигналы. Перед отправкой — сверка расчёта (`settleAll`, приёмка a1 У1): повисший резерв партнёра рассчитывается
// не позже чем через минуту, и его `plan.*` уходит тем же ходом. Там же — срок пакета 12 месяцев: сгорание и письма «пакет сгорит» за 30 дней (`srok.ts`, `srok-mail.ts`).
export async function POST(req: Request): Promise<Response> {
  const token = process.env.INTERNAL_API_TOKEN;
  if (!token || !safeEqual(req.headers.get("x-internal-token") ?? "", token)) {
    return NextResponse.json({ ok: false }, { status: 403 });
  }
  const signals = await flushSignals();
  // Z195-Э4: тревоги чтения планов (дом молчит, лист ждёт без чтения, «нет денег», потерянные вызовы) — всегда, не только при включённом API партнёров; сбой не роняет сигналы.
  const readAlarms = await flushReadAlarms().catch((e: unknown) => ({ error: e instanceof Error ? e.message.slice(0, 200) : "error" }));
  if (!partnerApiOn()) return NextResponse.json({ ok: true, ...signals });   // при выключенном API ответ прежний (страж partner-webhook-db); поле readAlarms — только при включённом
  const err = (e: unknown) => ({ error: e instanceof Error ? e.message.slice(0, 200) : "error" });
  const partnerSettled = await settleAll().catch(err);
  const partner = await flushPartnerWebhooks().catch(err);
  const partnerMail = await flushPartnerMails().catch(err);
  const partnerBurned = await burnAll().catch(err);   // срок пакета 12 мес: сгорание и очередь писем за 30 дней (srok.ts)
  const partnerSrokMail = await flushSrokMails().catch(err);
  const partnerTourMail = await flushTourMails().catch(err);   // «тур закончится» за 14 и за 3 суток (usloviya.json)
  // Подписка (Приложение № 2): ежемесячные счета — раз в 10 минут; повтор безопасен (один счёт на подписку и месяц), письмо со счётом дойдёт со следующего запуска.
  const subscription = new Date().getMinutes() % 10 === 0 ? await runSubscriptions().catch(err) : undefined;
  return NextResponse.json({ ok: true, ...signals, partnerSettled, partner, partnerMail, partnerBurned, partnerSrokMail, partnerTourMail, readAlarms, ...(subscription ? { subscription } : {}) });
}
