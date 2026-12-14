// Тур /try в новом дизайне (владелец TG 3283–3288): адрес тура отдаёт оболочку по кадру, прежняя страница тура — внутри неё в рамке.
// Всё прежнее работает: ворота, ключ агента, данные и версии — те же ответы `tour.ts`. `?staryj=1` — прежний тур без оболочки
// (туда же ведёт «Правка плана» и туда уходит сама оболочка, если страница внутри не поднялась). Выключатель —
// `novyj_dizajn` в `tools/scout/rules/tur-ekran.json` (false — прежний тур всем; вшит в сборку) или без сборки и перезапуска —
// пустой файл `tur-staryj` в папке данных пробы (прод: `docker exec remlab-app touch /app/data/trial/tur-staryj`; убрать файл — вернуть).
import { existsSync } from "node:fs";
import path from "node:path";
import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";
import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";
import { trialDir } from "./config";
import { obolochka, vstavitPerehodnik } from "./pokaz-sloy";

/** Что просит браузер: `obolochka` — человек открыл адрес тура; `vnutri` — это рамка самой оболочки; `staryj` — прежний тур. */
export type VidTura = { rezhim: "obolochka" | "vnutri" | "staryj"; lang: "ru" | "en"; q: string };

export function vidTura(q: URLSearchParams, dest: string | null, lang: "ru" | "en", dir = trialDir()): VidTura {
  const vklyuchen = (TUR_EKRAN as Record<string, unknown>).novyj_dizajn !== false && !existsSync(path.join(dir, "tur-staryj"));
  // `Sec-Fetch-Dest: iframe` — и при перезагрузке рамки, даже если страница переписала свой адрес и убрала `embed`
  const vnutri = q.get("embed") === "1" || dest === "iframe";
  const rezhim = !vklyuchen || q.get("staryj") === "1" ? "staryj" : vnutri ? "vnutri" : "obolochka";
  return { rezhim, lang, q: q.toString() };
}

export const obolochkaTura = (lang: "ru" | "en"): string => obolochka(SLOY, { lang });

/** Страница тура внутри оболочки: первым скриптом запоминаем свой адрес (страница его переписывает), в конце — переходник. */
export function vnutriOboloch(stranica: string, q: string): string {
  const m = stranica.match(/<head[^>]*>/i);
  if (!m || m.index === undefined) return stranica;
  const at = m.index + m[0].length;
  const adres = `<script>window.__POKAZ={q:${JSON.stringify(q).replace(/</g, "\\u003c")}};</script>`;
  return vstavitPerehodnik(stranica.slice(0, at) + adres + stranica.slice(at), SLOY);
}
