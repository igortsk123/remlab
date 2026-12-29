// Вход по ссылке из бота (Z177-n76, владелец TG 680/681/682): кнопка «Войти в кабинет» / «Войти в Админ» под кодом. Ссылка — случайный токен (не код), живёт в той же строке, что код из бота:
// срок и «использована» общие — вошли по ссылке: погас и код; ввели код: погасла и ссылка; вытеснили сверх трёх живых: погасли оба. Страница по GET токен НЕ читает и не гасит (предпросмотр
// Телеграма и антивирусы открывают адрес сами) — гасит только POST со страницы (`app/api/lk/login/link/route.ts`). Любая неудача отвечает одинаково: «ссылка устарела».
// Счёт неудач — как у кода (`recordFail`, 5 подряд закрывают этому адресу на 15 минут, `lib/login/engine.ts`); закрытый сотрудник/администратор по ссылке тоже не входит.

import { consumeAdminLink } from "@/lib/admin/login";
import { cleanToken, consumeStaffLink } from "@/lib/lk/login-code";
import { ipKey, isLocked, recordFail } from "@/lib/login/engine";

/** Кто это, пока токен не опознан: по адресу клиента, чтобы перебор токенов упирался в то же закрытие, что и перебор кода (способ «tg»). */
const LINK_WHO = "t:link";

export type LinkLogin = { kind: "staff"; staffId: number } | { kind: "admin"; phone: string } | null;

/** Гасит ссылку и отвечает, кто вошёл; null — не вошёл (причину не отдаём: нет такой, чужая, просрочена, уже использована, вход закрыт). */
export async function consumeLoginLink(tokenRaw: unknown, ip: string): Promise<LinkLogin> {
  const ipk = ipKey(ip);
  if (await isLocked(LINK_WHO, ipk, "tg")) return null;
  const token = cleanToken(tokenRaw);
  if (token) {
    const staff = await consumeStaffLink(token, ipk);
    if (typeof staff === "number") return { kind: "staff", staffId: staff };
    if (staff === "locked") return null;   // сотрудник закрыт: ссылка не входит и не жжётся; не неудача адреса
    const admin = await consumeAdminLink(token, ipk);
    if (typeof admin === "string" && admin !== "locked") return { kind: "admin", phone: admin };
    if (admin === "locked") return null;
  }
  await recordFail(LINK_WHO, ipk, "tg");
  return null;
}
