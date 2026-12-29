// Статус проверки товара «Модель есть» (владелец TG 872, ❓530/❓531): «Ожидает проверки» (модель есть, приёмки нет) · «Проверен» · «Ожидает переделки».
// Данные — из ручки a14 (`status_proverki` у товара, `POST …/otmetka`). Пока ручка поле не отдаёт — читаем его, если оно есть, иначе «нет данных»;
// имена полей предложены экраном и ждут a14. В контракт `contracts/magaziny.ts` (ведение a14) этот файл не лезет.

export type StatusProverki = "zhdet_proverki" | "proveren" | "zhdet_peredelki";
/** Что нажал владелец. «otkat» — откат прошлой отметки (сообщение «Отменить» после нажатия). */
export type Deystvie = "proveren" | "brak" | "ne_brak" | "otkat";
/** Кто смотрит: кнопки — только владельцу; сотруднику и партнёру плашки видны, кнопок нет. */
export type Rol = "vladelec" | "sotrudnik";

export const STATUS_LABEL: Record<StatusProverki, string> = { zhdet_proverki: "Ожидает проверки", proveren: "Проверен", zhdet_peredelki: "Ожидает переделки" };
export const STATUS_COLOR: Record<StatusProverki, "warning" | "success" | "error"> = { zhdet_proverki: "warning", proveren: "success", zhdet_peredelki: "error" };
export const STATUS_ORDER: readonly StatusProverki[] = ["zhdet_proverki", "proveren", "zhdet_peredelki"];

/** Кнопки владельца по статусу: у ожидающих проверки — «Проверен» и «Брак», у ожидающих переделки — «Не брак». */
export const KNOPKI: Record<StatusProverki, readonly Exclude<Deystvie, "otkat">[]> = { zhdet_proverki: ["proveren", "brak"], proveren: [], zhdet_peredelki: ["ne_brak"] };
export const KNOPKA_LABEL: Record<Exclude<Deystvie, "otkat">, string> = { proveren: "Проверен", brak: "Брак", ne_brak: "Не брак" };
/** Что станет после действия (для текста подтверждения и сообщения). */
export const POSLE: Record<Exclude<Deystvie, "otkat">, StatusProverki> = { proveren: "proveren", brak: "zhdet_peredelki", ne_brak: "zhdet_proverki" };

export const isStatus = (v: unknown): v is StatusProverki => typeof v === "string" && (STATUS_ORDER as readonly string[]).includes(v);

/** Статус проверки у товара: только у «Модель есть»; ручка поля пока нет или оно пустое — `null` («нет данных»). */
export const statusOf = (t: object | null | undefined): StatusProverki | null => {
  const v = (t as { status_proverki?: unknown } | null | undefined)?.status_proverki;
  return isStatus(v) ? v : null;
};
