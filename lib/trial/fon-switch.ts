// Выключатель «фото сразу» (Z30 Ф6): отдельный лёгкий модуль — без базы и очереди, чтобы его читали и страница тура (`tour-page.ts`: пульс), и постановка (`auto-photos-fon.ts`).
import FON_TRY from "@/tools/floorplan/etazhi/rules/fon-try.json";
import { trialReader } from "@/lib/trial/config";

/** Фото сразу включено: `foto_srazu` в `tools/floorplan/etazhi/rules/fon-try.json` ровно `true` и путь Этажей (`TRIAL_READER=etazhi`). `reader` подменяется в тестах. */
export const fonFotoOn = (reader: string = trialReader(), file: Record<string, unknown> = FON_TRY): boolean => file.foto_srazu === true && reader === "etazhi";
