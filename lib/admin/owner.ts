// Z177-n82/n83 (владелец TG 695/697): «Наш канал» в «Загрузках» (подписка или платное API, какая учётка, сумма) видит ТОЛЬКО владелец. Остальные сотрудники админки и партнёры — нет:
// колонку не рисуем, поля в ответе ручки нет, фильтр по нему не действует.
// Как определяется владелец: переменная службы `ADMIN_OWNER_PHONES` (через запятую/«;»/перевод строки, как `ADMIN_PHONES`) — телефоны владельцев. Входят в «Админ» все из `ADMIN_PHONES`;
// в подписанной cookie входа лежит только МАСКА телефона («+7 900 ***-**-67») — владелец тот, чья маска совпадает с маской телефона из `ADMIN_OWNER_PHONES`, который есть и в `ADMIN_PHONES`.
// Если такая же маска есть у другого администратора (первые 3 и последние 2 цифры) — различить нельзя, и право НЕ даётся никому из них (запрет по умолчанию). Нет переменной — владельца нет.
// Cookie без телефона (прежний вид, до 2 часов) — не владелец. Значения телефонов в коде, логах и ответах не появляются.

import { adminPhones } from "@/lib/admin/login";
import { ACTOR_UNKNOWN, adminActorOf, adminCookieFromHeader } from "@/lib/admin/session";
import { maskPhone, normalizePhone } from "@/lib/lk/phone";

const LIST = /[,;\n]+/;

/** Телефоны владельцев из `ADMIN_OWNER_PHONES` (нормализованные), только те, что есть среди администраторов (`ADMIN_PHONES`). */
export function ownerPhones(env: NodeJS.ProcessEnv = process.env): Set<string> {
  const admins = adminPhones(env);
  const out = new Set<string>();
  for (const part of (env.ADMIN_OWNER_PHONES ?? "").split(LIST)) {
    const p = normalizePhone(part);
    if (p && admins.has(p)) out.add(p);
  }
  return out;
}

/** «Кто вошёл» (маска из cookie) — владелец? Маска однозначна среди ВСЕХ администраторов и принадлежит владельцу; иначе нет. */
export function isOwnerActor(actor: string | null | undefined, env: NodeJS.ProcessEnv = process.env): boolean {
  if (!actor || actor === ACTOR_UNKNOWN) return false;
  const owners = ownerPhones(env);
  if (owners.size === 0) return false;
  const same = [...adminPhones(env)].filter((p) => maskPhone(p) === actor);
  return same.length === 1 && owners.has(same[0]!);
}

/** Запрос пришёл от владельца (звать после `isAdminRequest`): маска из подписанной cookie. */
export function isOwnerRequest(req: Request, now = Date.now(), env: NodeJS.ProcessEnv = process.env): boolean {
  return isOwnerActor(adminActorOf(adminCookieFromHeader(req.headers.get("cookie")), now, env), env);
}
