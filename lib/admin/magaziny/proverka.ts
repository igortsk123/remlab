// Статус проверки товара владельцем — ТОЛЬКО ЧТЕНИЕ (Z177-n59е, TG 872 ❓530/❓531): модель есть, приёмки нет → ждёт проверки; принял → проверен; брак → ждёт переделки.
// Хранилище приёмки — у a5, отметки (POST) пишет a11. Сюда хранилище приходит через интерфейс `ProverkaStore`; пока путь не назван — `hranilisheNePodklyucheno`:
// чтение даёт «нет данных» (`status_proverki = null`, экран пишет «нет данных»), список и карточка работают.

import type { Sostoyanie, StatusProverki } from "@/contracts/magaziny";

/** Что владелец отметил: принял или брак. */
export type Otmetka = "proveren" | "brak";
export type ProverkaZapis = { status: Otmetka; kto: string; kogda: string };

export type ProverkaStore = {
  /** Отметки по магазину: ключ — `model_id` товара. `null` — хранилище не отвечает/не подключено: статус неизвестен. */
  chitat(mid: number): Promise<Map<string, ProverkaZapis> | null>;
};

/** Пока a5 не назвал хранилище приёмки: читать нечего. */
export const hranilisheNePodklyucheno: ProverkaStore = { chitat: async () => null };

/** Статус проверки товара. Только у «Модель есть»; без данных хранилища (`zapisi === null`) — неизвестен (null). */
export function statusProverki(sostoyanie: Sostoyanie, zapisi: Map<string, ProverkaZapis> | null, modelId: string): StatusProverki | null {
  if (sostoyanie !== "model_est" || zapisi === null) return null;
  const z = zapisi.get(modelId);
  if (!z) return "ozhidaet_proverki";
  return z.status === "proveren" ? "proveren" : "ozhidaet_peredelki";
}
