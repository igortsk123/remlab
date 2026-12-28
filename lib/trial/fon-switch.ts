// Выключатель «фото сразу» (Z30 Ф6): отдельный лёгкий модуль — без базы и очереди, чтобы его читали и страница тура (`tour-page.ts`: пульс), и постановка (`auto-photos-fon.ts`).
import FON_TRY from "@/tools/floorplan/etazhi/rules/fon-try.json";
import RENDER_FOTO from "@/tools/floorplan/etazhi/rules/render-foto.json";
import { trialReader } from "@/lib/trial/config";

/** Очередь сайта (`trial_photo_tasks`, исполнитель DEV) — ЗАПАСНЫЙ путь заказа фото; основной — Salad у воркера (`Worker.tour_foto`, Z87). Решение директора 28.12 (Z177, spor Е-1): очередь сайта за выключателем
 *  `ochered_sajta` в `tools/floorplan/etazhi/rules/render-foto.json`; ровно `1` — путь работает (как раньше), иначе версия не ставится в обе очереди сразу (двойной расход). */
export const queueSiteOn = (file: Record<string, unknown> = RENDER_FOTO): boolean => file.ochered_sajta === 1;

/** Фото сразу включено: `foto_srazu` в `tools/floorplan/etazhi/rules/fon-try.json` ровно `true`, путь Этажей (`TRIAL_READER=etazhi`) И очередь сайта включена (`queueSiteOn`). `reader` и файлы подменяются в тестах. */
export const fonFotoOn = (reader: string = trialReader(), file: Record<string, unknown> = FON_TRY, render: Record<string, unknown> = RENDER_FOTO): boolean =>
  file.foto_srazu === true && reader === "etazhi" && queueSiteOn(render);
