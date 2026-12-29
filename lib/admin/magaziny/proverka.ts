// Статус проверки товара владельцем — ТОЛЬКО ЧТЕНИЕ (Z177-n59е, TG 872 ❓530/❓531): модель есть, приёмки нет → ждёт проверки; принял → проверен; брак → ждёт переделки.
// Хранилище приёмки — у a5, отметки (POST) пишет a11. Сюда хранилище приходит через интерфейс `ProverkaStore`; пока путь не назван — `hranilisheNePodklyucheno`:
// чтение даёт «нет данных», запись — ошибка (POST отвечает 503) (`status_proverki = null`, экран пишет «нет данных»), список и карточка работают.

import type { Sostoyanie, StatusProverki } from "@/contracts/magaziny";

/** Что владелец отметил: принял или брак. */
export type Otmetka = "proveren" | "brak";
export type ProverkaZapis = { status: Otmetka; kto: string; kogda: string };

export type ProverkaStore = {
  /** Отметки по магазину: ключ — `model_id` товара. `null` — хранилище не отвечает/не подключено: статус неизвестен. */
  chitat(mid: number): Promise<Map<string, ProverkaZapis> | null>;
  /** Записать отметку «проверен» / «брак» с «кто/когда» (адаптер a11 к приёмке мешей a5). */
  zapisat(mid: number, modelId: string, status: Otmetka, kto: string, kogda: string): Promise<void>;
  /** Снять отметку «брак» (товар снова «ждёт проверки»). */
  snyat(mid: number, modelId: string): Promise<void>;
};

/** Пока a5 не назвал хранилище приёмки: читать нечего. */
export class HranilisheNePodklyucheno extends Error {
  constructor() {
    super("hranilishche_ne_podklyucheno");
  }
}
export const hranilisheNePodklyucheno: ProverkaStore = {
  chitat: async () => null,
  zapisat: async () => { throw new HranilisheNePodklyucheno(); },
  snyat: async () => { throw new HranilisheNePodklyucheno(); },
};

/** Статус проверки товара. Только у «Модель есть»; без данных хранилища (`zapisi === null`) — неизвестен (null). */
export function statusProverki(sostoyanie: Sostoyanie, zapisi: Map<string, ProverkaZapis> | null, modelId: string): StatusProverki | null {
  if (sostoyanie !== "model_est" || zapisi === null) return null;
  const z = zapisi.get(modelId);
  if (!z) return "ozhidaet_proverki";
  return z.status === "proveren" ? "proveren" : "ozhidaet_peredelki";
}
