// Статус проверки товара владельцем — ТОЛЬКО ЧТЕНИЕ (Z177-n59е, TG 872 ❓530/❓531): модель есть, приёмки нет → ждёт проверки; принял → проверен; брак → ждёт переделки.
// Хранилище приёмки — у a5, отметки (POST) пишет a11. Сюда хранилище приходит через интерфейс `ProverkaStore`; пока путь не назван — `hranilisheNePodklyucheno`:
// чтение даёт «нет данных», запись — ошибка (POST отвечает 503) (`status_proverki = null`, экран пишет «нет данных»), список и карточка работают.

import type { Itog, Sostoyanie, StatusProverki } from "@/contracts/magaziny";

/** Что владелец отметил: принял, брак или ещё ничего (`ozhidaet` — товар в приёмке есть, отметки нет). */
export type Otmetka = "proveren" | "brak";
/** Запись по товару: `status` — для трёх статусов списка, `itog` — точный итог из пяти (Z177-n99), `gk` — ключ модели, которую видит экран. */
/** `comment` — «Что не так» владельца к «Брак» (последнее непустое по этой модели; только при браке/замене), уже без разметки, ≤300. */
export type ProverkaZapis = { status: Otmetka | "ozhidaet"; kto: string; kogda: string; itog?: Itog; gk?: string; comment?: string | null };

/** Исход записи: `ok` — применено (или уже так и было, `povtor`); иначе код отказа и HTTP для ручки (коды — `otmetkaOshibkaKod`). */
export type OtmetkaIskhod =
  | { ok: true; kogda: string; itog: Itog; gk: string; povtor?: true }
  | { ok: false; http: 400 | 404 | 409 | 500; code: string; error: string };

/** Хранилище отметок: чтение — для списка и карточки, запись — через приёмку мешей (адаптер a11 `proverka-store-mesh.ts`). `gk` — ключ модели, которую видел экран. */
export type ProverkaStore = {
  /** Отметки по магазину: ключ — `model_id` товара. `null` — хранилище не отвечает/не подключено: статус неизвестен. */
  chitat(mid: number): Promise<Map<string, ProverkaZapis> | null>;
  /** «Проверен». Брак стоит — 409 `brak_stoit`; уже проверен — 200 `povtor`. */
  proveren(mid: number, eid: string, kto: string, gk: string): Promise<OtmetkaIskhod>;
  /** «Брак»: переделка (третий раз — замена). Уже брак — 200 `povtor`. */
  brak(mid: number, eid: string, kto: string, gk: string, comment?: string): Promise<OtmetkaIskhod>;
  /** «Не брак»: снять брак. Брака нет — 200 `povtor` без изменений. */
  neBrak(mid: number, eid: string, kto: string, gk: string): Promise<OtmetkaIskhod>;
};

/** Пока a5 не назвал хранилище приёмки: читать нечего. */
export class HranilisheNePodklyucheno extends Error {
  constructor() {
    super("hranilishche_ne_podklyucheno");
  }
}
export const hranilisheNePodklyucheno: ProverkaStore = {
  chitat: async () => null,
  proveren: async () => { throw new HranilisheNePodklyucheno(); },
  brak: async () => { throw new HranilisheNePodklyucheno(); },
  neBrak: async () => { throw new HranilisheNePodklyucheno(); },
};

/** Статус проверки товара. Только у «Модель есть»; без данных хранилища (`zapisi === null`) — неизвестен (null). */
export function statusProverki(sostoyanie: Sostoyanie, zapisi: Map<string, ProverkaZapis> | null, modelId: string): StatusProverki | null {
  if (sostoyanie !== "model_est" || zapisi === null) return null;
  const z = zapisi.get(modelId);
  if (!z || z.status === "ozhidaet") return "ozhidaet_proverki";
  return z.status === "proveren" ? "proveren" : "ozhidaet_peredelki";
}

/** Итог владельца (пять значений). Только у «Модель есть»; хранилище молчит — null; записи нет — «ждёт проверки». */
export function itogProverki(sostoyanie: Sostoyanie, zapisi: Map<string, ProverkaZapis> | null, modelId: string): Itog | null {
  if (sostoyanie !== "model_est" || zapisi === null) return null;
  const z = zapisi.get(modelId);
  if (!z) return "ozhidaet";
  return z.itog ?? (z.status === "ozhidaet" ? "ozhidaet" : z.status === "proveren" ? "proveren" : "brak");
}

/** «Что не так» к браку: без разметки и служебных знаков, пробелы сжаты, не длиннее KOMMENT_MAX (лишнее обрезается, а не отказ). Пусто → undefined. */
export const KOMMENT_MAX = 300;
export function ochistitKomment(raw: unknown): string | undefined {
  if (typeof raw !== "string") return undefined;
  const t = raw.replace(/<[^>]*>/g, " ").replace(/[<>]/g, " ").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, KOMMENT_MAX).trim();
  return t === "" ? undefined : t;
}

/**
 * Причина брака для карточки (Z177-n59р): последнее НЕПУСТОЕ «Что не так» из журнала решений ЭТОЙ модели (`gk`). Журнал — новыми сверху.
 * Только при итоге «брак»/«замена»: после «Не брак» и при приёмке без причины — `null`. Разметка снимается и на чтении (запись её уже чистит).
 */
export function prichinaBraka(itog: Itog | undefined, gk: string | undefined, resheniya: readonly { generationKey: string; comment: string | null }[]): string | null {
  if (itog !== "brak" && itog !== "zamena") return null;
  for (const r of resheniya) {
    if (r.generationKey !== gk) continue;
    const t = ochistitKomment(r.comment);
    if (t) return t;
  }
  return null;
}
