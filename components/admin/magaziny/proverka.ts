// Статус проверки товара «Модель есть» (владелец TG 872, ❓530/❓531): «Ожидает проверки» (модель есть, приёмки нет) · «Проверен» · «Ожидает переделки».
// Данные — из ручки a14 (контракт `contracts/magaziny.ts`: `status_proverki` у товара, фильтр `?status=`, `POST …/tovary/<id>/otmetka {action}`).

import type { Itog, OtmetkaOshibkaKod, StatusProverki } from "@/contracts/magaziny";

export type { Itog, StatusProverki };
/** Что нажал владелец (поле `action` запроса). */
export type Deystvie = "proveren" | "brak" | "ne_brak";
/** «Что не так» при браке — по желанию, до 300 символов (ручка отметки принимает необязательный `comment`). */
export const COMMENT_MAX = 300;
/** Текст поля → то, что уходит в запрос и показывается сразу после отметки: ТЕ ЖЕ правила, что у сервера (`ochistitKomment`) — без разметки и служебных знаков, пробелы сжаты, не длиннее предела,
 *  иначе до перезагрузки причина выглядела бы иначе («<b>x</b>» → после — «x»). Пусто — `undefined` (поле в запрос не кладём). */
export const kommentarOf = (text: string | null | undefined): string | undefined => {
  const t = (text ?? "").replace(/<[^>]*>/g, " ").replace(/[<>]/g, " ").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, COMMENT_MAX).trim();
  return t ? t : undefined;
};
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
export const statusOf = (t: { status_proverki?: StatusProverki | null } | null | undefined): StatusProverki | null => isStatus(t?.status_proverki) ? t.status_proverki : null;

/**
 * Что сказать владельцу, если отметка не прошла: фраза по КОДУ из тела ответа (`error`), а не по числу — под 409 у ручки четыре разные причины.
 * Слово «ручка» владельцу не пишем (дизайн-приёмка d1, п.4). Нет кода — по числу: 503/501 — запись ещё не подключена (статус прежний).
 */
export const otmetkaOshibka = (code: OtmetkaOshibkaKod | null, status: number | null = null): string => {
  switch (code) {
    case "stale": return "Модель обновилась — карточка перечитана, нажмите ещё раз. Статус прежний.";
    case "brak_stoit": return "Сначала снимите брак («Не брак»). Статус прежний.";
    case "state_conflict": return "Отметку уже поменяли в другом месте (например, брак поставлен в приёмке мешей — снимите его там). Обновите страницу. Статус прежний.";
    case "net_modeli": return "Отметить можно только товар с готовой моделью. Статус прежний.";
    case "pending": case "queued": return "Прошлая отметка отправлена — ждём подтверждения конвейера, повторите позже. Статус прежний.";
    case "limit": return "Слишком много отметок подряд — подождите минуту. Статус прежний.";
    case "hranilishche_ne_podklyucheno": return "Отметка пока не сохраняется — запись ещё не готова. Статус прежний.";
    case "forbidden": case "not_found": return "Отметка недоступна для этого входа. Статус прежний.";
    case "bad_body": case "server_error": return "Отметка не прошла. Статус прежний.";
    default: break;
  }
  if (status === 503 || status === 501) return "Отметка пока не сохраняется — запись ещё не готова. Статус прежний.";
  if (status === 429) return "Слишком много отметок подряд — подождите минуту. Статус прежний.";
  if (status === 404 || status === 403) return "Отметка недоступна для этого входа. Статус прежний.";
  return "Отметка не прошла. Статус прежний.";
};

// ── Точный итог владельца (договор с a11, Z177-n59и/n59н): `itog` в ответе отметки и, если ручка отдаёт, у товара ──
// Трёх статусов `status_proverki` мало: «не брак» в них = «проверен», а третий «Брак» подряд — замена. Источник — поле `itog` контракта (a11); нет его — выводим из `status_proverki`.
export const ITOG_LABEL: Record<Itog, string> = { ozhidaet: "Ожидает проверки", proveren: "Проверен", brak: "Ожидает переделки", ne_brak: "Не брак", zamena: "Ожидает замены" };
export const ITOG_COLOR: Record<Itog, "gray" | "success" | "error"> = { ozhidaet: "gray", proveren: "success", brak: "error", ne_brak: "success", zamena: "error" };
/** Кнопки владельца по итогу: «Не брак» снят брак, но проверка пройдена — снова можно «Брак» (повторный брак; третий подряд ручка a11 превращает в замену); у «Ожидает замены» кнопок нет. */
export const ITOG_KNOPKI: Record<Itog, readonly Deystvie[]> = { ozhidaet: ["proveren", "brak"], proveren: [], brak: ["ne_brak"], ne_brak: ["brak"], zamena: [] };
export const itogOfStatus = (s: StatusProverki | null): Itog | null => (s === "ozhidaet_proverki" ? "ozhidaet" : s === "proveren" ? "proveren" : s === "ozhidaet_peredelki" ? "brak" : null);
export const isItog = (v: unknown): v is Itog => typeof v === "string" && Object.prototype.hasOwnProperty.call(ITOG_LABEL, v);
/** Итог из ответа ручки или карточки товара: поле `itog`, иначе из `status_proverki`; ничего — `null` («нет данных»). */
export const itogOf = (o: { itog?: Itog | null; status_proverki?: StatusProverki | null } | null | undefined): Itog | null => isItog(o?.itog) ? o.itog : itogOfStatus(statusOf(o));
/** Что станет после действия — для вопроса подтверждения (повторный «Брак» после «Не брак» может стать заменой). */
export const stanet = (a: Deystvie, from: Itog | null): string =>
  a === "brak" && from === "ne_brak" ? "ожидает переделки или замены" : ITOG_LABEL[a === "proveren" ? "proveren" : a === "brak" ? "brak" : "ne_brak"].toLowerCase();
