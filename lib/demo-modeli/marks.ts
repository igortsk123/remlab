// Отметки «Брак» владельца на страницах «демо моделей» (Z98, слова владельца TG 3780–3785). Брак ставит только человек: одна кнопка на товар,
// нажал — в браке, снял — нет; не нажата — годен. Страница статичная (tools/ops/demo_modeli_page.py → /test/<имя>/), запись — сюда.
// Тело несёт ЖЕЛАЕМОЕ состояние (bad: true/false), а не «переключить»: двойной клик и две вкладки не переворачивают отметку наоборот.
// Только отметка: ничего не запускает и не ставит в очередь переделки (в отличие от «брака» /lab/mesh-check).

import { sql } from "drizzle-orm";
import { z } from "zod";
import { rows } from "@/lib/trial/sql";

export const PAGE_RE = /^[a-z0-9][a-z0-9-]{0,60}$/;
export const ITEM_RE = /^[A-Za-z0-9_-]{1,80}$/;

export const MarkBody = z.object({ page: z.string().regex(PAGE_RE), item: z.string().regex(ITEM_RE), bad: z.boolean() }).strict();
export type MarkIn = z.infer<typeof MarkBody>;

/** Товары страницы в браке (остальные — годны). Кривое имя страницы — пусто, не ошибка. */
export async function badItems(page: string): Promise<string[]> {
  if (!PAGE_RE.test(page)) return [];
  const got = await rows<{ item: string }>(sql`select item from demo_modeli_marks where page = ${page} and bad order by item`);
  return got.map((r) => r.item);
}

/** Один оператор: отметка и строка журнала пишутся вместе или не пишутся вовсе. */
export async function setMark(m: MarkIn): Promise<void> {
  await rows(sql`with up as (
      insert into demo_modeli_marks (page, item, bad) values (${m.page}, ${m.item}, ${m.bad})
      on conflict (page, item) do update set bad = excluded.bad, updated_at = now()
      returning page, item, bad)
    insert into demo_modeli_marks_log (page, item, bad) select page, item, bad from up`);
}
