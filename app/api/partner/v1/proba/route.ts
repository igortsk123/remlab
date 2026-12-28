import { PARTNER_HEADERS, papiFail, papiJson, partnerOf } from "@/lib/partner-api/http";
import { MB, PROBA_SIZES_MB, PROBA_SLOT_MAX_MS, probaStream, readProba } from "@/lib/partner-api/proba";
import { takeProbaSlot, UPLOAD_RETRY_SEC } from "@/lib/partner-api/uploads";
import { checkLimits, PRESETS } from "@/lib/ratelimit";
import { limitResponse } from "@/lib/ratelimit/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Проба связи (П5, `lib/partner-api/proba.ts`): `GET ?mb=1|15` — столько случайных байт, отпечаток sha256 — в `X-Proba-Sha256`;
// `POST` — тело до 15 МБ, в ответ число байт и отпечаток. Ключ, выключатель и частота — как у прочих ручек v1, плюс свой предел (60 в час на партнёра).
// Генерации не тратит, байты не храним. Не больше двух проб партнёра разом (`takeProbaSlot`): третья — 429 `too_many_probes`;
// тело GET — потоком по 64 КБ, без 15 МБ в памяти (приёмка a1 У2: 30 одновременных проб роняли приложение при mem_limit 1g).

async function probaLimited(partnerId: string): Promise<Response | null> {
  const r = await checkLimits(PRESETS.partnerProba(partnerId));
  return r.ok ? null : limitResponse(r);
}

export async function GET(req: Request): Promise<Response> {
  const who = await partnerOf(req, { readStopped: true });   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped
  if ("res" in who) return who.res;
  const mb = Number(new URL(req.url).searchParams.get("mb"));
  if (!PROBA_SIZES_MB.includes(mb)) return papiFail(400, "bad_size");
  const limited = await probaLimited(who.partner.partnerId);
  if (limited) return limited;
  const release = takeProbaSlot(who.partner.partnerId);
  if (!release) return busy();
  const timer = setTimeout(release, PROBA_SLOT_MAX_MS);
  timer.unref?.();
  const { sha256, body } = probaStream(mb * MB, () => {
    clearTimeout(timer);
    release();
  });
  return new Response(body, {
    headers: {
      ...PARTNER_HEADERS,
      "Content-Type": "application/octet-stream",
      "Content-Length": String(mb * MB),
      "X-Proba-Sha256": sha256,
    },
  });
}

const busy = (): Response => papiFail(429, "too_many_probes", { "Retry-After": String(UPLOAD_RETRY_SEC) });

export async function POST(req: Request): Promise<Response> {
  const who = await partnerOf(req);
  if ("res" in who) return who.res;
  const limited = await probaLimited(who.partner.partnerId);
  if (limited) return limited;
  const release = takeProbaSlot(who.partner.partnerId);
  if (!release) return busy();
  const t0 = Date.now();
  const r = await readProba(req).finally(release);
  if (!r.ok) return papiFail(r.error === "too_large" ? 413 : 400, r.error);
  return papiJson({ bytes: r.bytes, sha256: r.sha256, ms: Date.now() - t0 });
}
