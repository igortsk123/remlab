// Роль на странице товара: кнопки отметки («Проверен», «Брак», «Не брак») видит только владелец — тот же допуск, что у ручки отметки (`lib/admin/magaziny/otmetka.ts` → `isOwnerRequest`).
// Сотрудник «Админа» плашку статуса видит, кнопок нет (c5, 29.12: раньше роль была зашита «владелец», и сотрудник видел кнопки, а ручка отвечала 404).
// Серверная функция страницы: cookie берётся из заголовков запроса страницы; нет cookie или маска не владельца — «сотрудник» (запрет по умолчанию).

import type { Rol } from "@/components/admin/magaziny/proverka";

/** Роль по cookie запроса; `isOwner` — проверка владельца (по умолчанию `isOwnerRequest` из `lib/admin/owner.ts`, подставляется в тестах). */
export function rolOfCookie(cookie: string | null | undefined, isOwner: (req: Request) => boolean): Rol {
  const req = new Request("http://localhost/", { headers: cookie ? { cookie } : {} });
  return isOwner(req) ? "vladelec" : "sotrudnik";
}
