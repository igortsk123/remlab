// Один вход у ручек страницы «Доработать»: выключатель → лимит запросов → ключ владельца. Не прошёл — 404 «нет такого».

import { dorabotkaOn } from "@/lib/etazhi/dorabotka";
import { guard } from "@/lib/ratelimit/http";
import { fail } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";

export async function dopusk(req: Request): Promise<Response | null> {
  if (!dorabotkaOn()) return fail(404, "not_found");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  return isOwnerRequest(req) ? null : fail(404, "not_found");
}
