// Статус проверки товара «Модель есть» (владелец TG 872, ❓530/❓531): «Ожидает проверки» (модель есть, приёмки нет) · «Проверен» · «Ожидает переделки».
// Данные — из ручки a14 (контракт `contracts/magaziny.ts`: `status_proverki` у товара, фильтр `?status=`, `POST …/tovary/<id>/otmetka {action}`).

import type { StatusProverki } from "@/contracts/magaziny";

export type { StatusProverki };
/** Что нажал владелец (поле `action` запроса). */
export type Deystvie = "proveren" | "brak" | "ne_brak";
/** Кто смотрит: кнопки — только владельцу; сотруднику и партнёру плашки видны, кнопок нет. */
export type Rol = "vladelec" | "sotrudnik";

export const STATUS_LABEL: Record<StatusProverki, string> = { ozhidaet_proverki: "Ожидает проверки", proveren: "Проверен", ozhidaet_peredelki: "Ожидает переделки" };
/** «Ожидает проверки» — серая (янтарь у нас «ждёт оплаты», а ожидающих проверки — почти весь каталог; дизайн-приёмка d1, 19:50). */
export const STATUS_COLOR: Record<StatusProverki, "gray" | "success" | "error"> = { ozhidaet_proverki: "gray", proveren: "success", ozhidaet_peredelki: "error" };
export const STATUS_ORDER: readonly StatusProverki[] = ["ozhidaet_proverki", "proveren", "ozhidaet_peredelki"];

/** Кнопки владельца по статусу: у ожидающих проверки — «Проверен» и «Брак», у ожидающих переделки — «Не брак», у проверенных нет. */
export const KNOPKI: Record<StatusProverki, readonly Deystvie[]> = { ozhidaet_proverki: ["proveren", "brak"], proveren: [], ozhidaet_peredelki: ["ne_brak"] };
export const KNOPKA_LABEL: Record<Deystvie, string> = { proveren: "Проверен", brak: "Брак", ne_brak: "Не брак" };
/** Кнопка подтверждения — говорит, что именно произойдёт («Да, отметить» было непонятно). */
export const PODTVERDI_LABEL: Record<Deystvie, string> = { proveren: "Отметить проверенным", brak: "Отметить брак", ne_brak: "Снять брак" };
/** Что станет после действия (для текста подтверждения и сообщения). */
export const POSLE: Record<Deystvie, StatusProverki> = { proveren: "proveren", brak: "ozhidaet_peredelki", ne_brak: "ozhidaet_proverki" };

export const isStatus = (v: unknown): v is StatusProverki => typeof v === "string" && (STATUS_ORDER as readonly string[]).includes(v);

/** Статус проверки у товара: только у «Модель есть»; поле пустое — `null` («нет данных»). */
export const statusOf = (t: object | null | undefined): StatusProverki | null => {
  const v = (t as { status_proverki?: unknown } | null | undefined)?.status_proverki;
  return isStatus(v) ? v : null;
};

/**
 * Что сказать владельцу, если отметка не прошла (ответ ручки не 2xx). Слово «ручка» владельцу не пишем (дизайн-приёмка d1, п.4).
 * 503/501 — запись ещё не подключена («скоро»): статус прежний.
 */
export const otmetkaOshibka = (status: number | null): string => {
  if (status === 503 || status === 501) return "Отметка пока не сохраняется — запись ещё не готова. Статус прежний.";
  if (status === 429) return "Слишком много отметок подряд — подождите минуту. Статус прежний.";
  if (status === 409) return "Отметить можно только товар с готовой моделью. Статус прежний.";
  if (status === 404 || status === 403) return "Отметка недоступна для этого входа. Статус прежний.";
  return "Отметка не прошла. Статус прежний.";
};
