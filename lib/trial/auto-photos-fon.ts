// Фото сразу (Z30 Ф6, план советника fon-try-07 § 2, ❓ 4): автофото ставим не ПОСЛЕ «Подтвердить», а когда мебель опубликована, пока риелтор проверяет планировку.
// Выключатель `foto_srazu` (`tools/floorplan/etazhi/rules/fon-try.json`, по умолчанию ВЫКЛ) и путь Этажей (`TRIAL_READER=etazhi`): иначе ничего не меняется.
// Условия постановки (все): версия данных — режим 2 с готовой мебелью во ВСЕХ комнатах (`furnishedVersion`), страница агента подавала знак не давнее `fon_pulse_s` секунд
// (`page_seen_at`, `repo-pulse.ts`), потолки тура и суток (`fon_tour_cap_rub`, `fon_daily_cap_rub` в `tour-auto-photos.json`; сейчас `null` — без потолка, владелец TG 6356; нет поля — 0, ничего не тратит). Сама постановка —
// прежняя очередь (`enqueueAutoPhotos`: партия + задачи-резервы, UNIQUE «комната × подпись расстановки × позы» — повтор по той же расстановке не ставит ничего; правка комнаты
// меняет подпись — снимается только она, старое фото к новой расстановке не относится, ADR-0434). Сети здесь нет; сбой не ломает публикацию (точка сохранения).

import { sql } from "drizzle-orm";
import { AUTO_RULES, type AutoRules } from "@/lib/trial/auto-photos-pick";
import { enqueueAutoPhotosSafe, type AutoQueued } from "@/lib/trial/auto-photos-queue";
import { fonFotoOn } from "@/lib/trial/fon-switch";
import { furnishedVersion } from "@/lib/trial/repo-confirm";
import { q, type Tx } from "@/lib/trial/repo-rebuild";

export { fonFotoOn };

const num = (v: unknown, d: number): number => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : d);

/** Потолок «фото сразу»: `null` в правиле — БЕЗ потолка (слово владельца, TG 6356: бесконечность, сравнение «больше потолка» не срабатывает никогда);
 *  число — потолок в рублях; нет поля или кривое значение — 0 (ничего не тратит: ошибка в файле не открывает расход). */
const cap = (v: unknown): number => (v === null ? Number.POSITIVE_INFINITY : num(v, 0));

/** Число комнат «фото сразу»: `null` — без лимита (решение директора 28.12, Z177: все пригодные комнаты); число — не больше, чем у подтверждения; нет поля или кривое — 3, как было. */
const fonMaxRooms = (base: AutoRules): number =>
  base.fon_max_rooms === null ? Number.POSITIVE_INFINITY : Math.min(base.max_rooms, Math.max(0, Math.floor(num(base.fon_max_rooms, 3))));

/** Правила постановки «фото сразу»: те же, что у подтверждения, но потолки, число комнат и виды комнат — свои. */
export function fonRules(base: AutoRules = AUTO_RULES): AutoRules {
  return { ...base, tour_cap_rub: cap(base.fon_tour_cap_rub), daily_cap_rub: cap(base.fon_daily_cap_rub), max_rooms: fonMaxRooms(base), all_kinds: base.fon_all_kinds === true };
}

/** Окно пульса страницы, секунды (правило `fon_pulse_s`); кривое — 0 (пульс не считается свежим никогда). */
export const pulseWindowS = (base: AutoRules = AUTO_RULES): number => num(base.fon_pulse_s, 0);

/** Страница агента открыта (знак не давнее окна). */
export async function pageIsOpen(tx: Tx, jobId: string, windowS: number): Promise<boolean> {
  if (windowS <= 0) return false;
  const [r] = await q<{ open: boolean }>(tx, sql`select coalesce(page_seen_at > now() - make_interval(secs => ${windowS}), false) as open from trial_jobs where id = ${jobId}`);
  return r?.open === true;
}

export type FonSkip = "off" | "not_furnished" | "page_closed" | "bad_bundle";
export type FonOpts = { reader?: string; file?: Record<string, unknown>; rules?: AutoRules; /** правила `render-foto.json` (выключатель очереди сайта `ochered_sajta`, Z177); тесты подменяют */ render?: Record<string, unknown> };
export type FonResult = { queued: AutoQueued | "failed" } | { skipped: FonSkip };

/** Версия данных опубликована воркером (`publishBundle`, внутри его транзакции): ставим фото, если всё выше сошлось. `rebuildId` партии — `fon-<тур>-<версия>`: одна партия на версию. */
export async function enqueueFonPhotos(tx: Tx, a: { jobId: string; version: number; json: string }, o: FonOpts = {}): Promise<FonResult> {
  if (!fonFotoOn(o.reader, o.file, o.render)) return { skipped: "off" };
  let bundle: unknown;
  try { bundle = JSON.parse(a.json); } catch { return { skipped: "bad_bundle" }; }
  if (!furnishedVersion(bundle)) return { skipped: "not_furnished" };
  const base = o.rules ?? AUTO_RULES;
  // чтение пульса — своей точкой сохранения: нет колонки (057 не применён) — не «оборванная транзакция» публикации, а «страница закрыта»
  const open = await tx.transaction((sp) => pageIsOpen(sp, a.jobId, pulseWindowS(base))).catch(() => false);
  if (!open) return { skipped: "page_closed" };
  return { queued: await enqueueAutoPhotosSafe(tx, { jobId: a.jobId, version: a.version, rebuildId: `fon-${a.jobId}-${a.version}`, json: a.json }, fonRules(base)) };
}
