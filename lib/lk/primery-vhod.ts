// «Инструкция для программиста» в кабинете, плашка ключа над «Примерами кода» (M7, состояние d-spisok; план Астры №629, Z4240): что страница знает про ключи партнёра.
// Раньше это считалось прямо в `app/lk/dokumentaciya/page.tsx`; здесь то же самое чистой функцией, чтобы правило проверялось тестом, а не только глазами:
//   • ключи компании видит и создаёт только тот, у кого право `keys.company` (администратор; у остановленной компании права урезаны до чтения — права нет);
//   • «ключа нет» (`serverNone`) — только по настоящему списку ключей из базы: нет ни одного ДЕЙСТВУЮЩЕГО ключа сайта (отозванные и служебный ключ «Проверки подключения» не считаются);
//   • нет права или список не получен (`null`) — ничего не выдумываем: плашка «ВАШ_КЛЮЧ → ваш ключ» без кнопок, не «ключа нет» и не «ключ есть»;
//   • «Создать ключ» — только если ключа нет и право есть; ссылка «Ключи →» — только с правом.

import type { Perm } from "@/lib/access/roles";

/** Куда ведёт «Ключи →». */
export const KEYS_HREF = "/lk/klyuchi";

/** Что нужно от списка ключей партнёра (`KeysData` из `lib/lk/keys.ts` — его подмножество). */
export type PrimeryKeys = { keys: readonly { active: boolean; service?: boolean }[] };

export type PrimeryVhod = { serverNone: boolean; canCreate: boolean; keysHref: string | null };

/** `keys` — список ключей партнёра из базы (`lkKeys`); `null` — его не спрашивали (нет права) или партнёра не нашли. */
export function primeryVhod(perms: readonly Perm[], keys: PrimeryKeys | null): PrimeryVhod {
  const canKeys = perms.includes("keys.company");
  const serverNone = canKeys && keys !== null && !keys.keys.some((k) => k.active && !k.service);
  return { serverNone, canCreate: canKeys && serverNone, keysHref: canKeys ? KEYS_HREF : null };
}
