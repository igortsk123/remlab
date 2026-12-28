// Очередь пересборок по лейнам (Z177 Д1, контракт `kontrakt-d.md` § 3 и § 10). Выбор строки `trial_rebuilds` для воркера /try и воркера партнёров.
// Очередь партнёров существует только при `PARTNER_API=1` (как у заданий, `lib/partner-api/lane.ts`); выключен — фильтров нет, SQL как раньше.
import { type SQL, sql } from "drizzle-orm";
import { type Lane, laneFilter } from "@/lib/partner-api/lane";
import { partnerApiOn, partnerRoutesOn } from "@/lib/partner-api/switch";

/** Допуск воркера партнёров к пересборкам: API включён И `PARTNER_REBUILDS=1`. Выключено — как сейчас (партнёрский воркер заданий берёт, пересборок нет). */
export const partnerRebuildsOn = (): boolean => partnerRoutesOn() && process.env.PARTNER_REBUILDS === "1";   // сборка2: только PARTNER_API (вход TRY_LOGIN на очередь пересборок партнёров не влияет)

/** Добавка к условию выбора пересборки (алиасы `j` — задание, `x` — пересборка): партнёру — только задания с `partner_id` и виды `edit`/`oblast`
 *  (`furnish`/`listing`/`reparse` — никогда), воркеру /try — только задания без `partner_id`; API выключен — пусто. */
export const rebuildLane = (lane: Lane): SQL => {
  const base = laneFilter(sql`j`, lane);
  return lane === "partner" && partnerApiOn() ? sql`${base} and x.kind in ('edit', 'oblast')` : base;
};
