// Единый словарь причин «кадра нет» (Z177 зона Е): один файл правил `tools/floorplan/etazhi/rules/foto-prichiny.json` на оба пути заказа фото (Salad — воркер, очередь сайта)
// и на страницу. Python читает тот же файл (`etazhi/render_foto.py:prichina`). Неизвестный код — `unknown` (причину не выдумываем, но и пустого текста не показываем).

import DICT from "@/tools/floorplan/etazhi/rules/foto-prichiny.json";

export type FotoReason = { code: string; ru: string; en: string; who: "agent" | "system"; retry: boolean; spend: boolean };

const TABLE = DICT as unknown as Record<string, Partial<FotoReason> & { ru?: string; en?: string }>;
const CODE_RE = /^[a-z_]{1,40}$/;

/** Все известные коды (без служебных `_…`). */
export const FOTO_CODES: string[] = Object.keys(TABLE).filter((k) => !k.startsWith("_"));

/** Причина по коду: текст RU/EN, кто может исправить, повторяем ли, были ли траты. Нет кода в словаре — `unknown`. */
export function fotoReason(code: string | null | undefined): FotoReason {
  const c = typeof code === "string" && CODE_RE.test(code) && TABLE[code] ? code : "unknown";
  const e = TABLE[c]!;
  return { code: c, ru: e.ru ?? "", en: e.en ?? "", who: e.who === "agent" ? "agent" : "system", retry: e.retry === true, spend: e.spend === true };
}
