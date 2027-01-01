// Данные состояния M7 «d-oshibka» (Z3133, задача плана Астры №637, тип А): в документации API «Примеры кода» человек нажал «Создать ключ» — и ключ не создался.
// Что видно по макету vozdukh/m7 (данные — maket-vse/sverka-en-dannye/izvlecheno.json, ключ m7, состояние d-oshibka): плашка «Ключа нет», основная кнопка «Создать ключ»,
// под плашкой красная строка «Не получилось создать ключ. Попробуйте ещё раз.»; ссылки «Ключи →» нет, в коде остаётся метка «ВАШ_КЛЮЧ».
// Чистая функция: из известных входных (кто смотрит, что ответил сервер на создание ключа) считает вид. Ничего не пишет, в сеть и в базу не ходит, настоящих людей и ключей нет.
// Плашку и годность ключа считает тот же код, что и страница (`lib/partner-api/primery-koda.ts`), тексты ошибки и кнопки записаны здесь по макету — страница обязана с ними совпасть (задача Б №638).

import { copyText, keyBar, keyOk, LANGS, PRIMERY_KEY_MARK, type KeyBar, type Lang } from "@/lib/partner-api/primery-koda";

export const STATE_ID = "d-oshibka";
export const SCREEN_ID = "m7";

/** Тексты по макету (RU). Менять только вместе с макетом. */
export const MAKET = {
  barTitle: "Ключа нет",
  createLabel: "Создать ключ",
  keysLinkLabel: "Ключи →",
  errorText: "Не получилось создать ключ. Попробуйте ещё раз.",
  menuCurrent: "Инструкция для программиста",
} as const;

/** Ответ сервера на «создать ключ»: HTTP-ответ с кодом и телом либо обрыв связи. */
export type CreateAnswer = { kind: "http"; status: number; body: { key?: unknown; error?: string } } | { kind: "network" };

export type FixtureInput = {
  /** У компании нет ни одного действующего ключа сайта. */
  serverNone: boolean;
  /** Смотрит администратор компании — ему можно создать ключ отсюда. */
  canCreate: boolean;
  /** Куда ведёт «Ключи →»; без входа — null. */
  keysHref: string | null;
  /** Что ответил сервер на нажатие «Создать ключ». */
  answer: CreateAnswer;
};

/** Известные входные состояния: администратор компании без ключей, сервер ответил ошибкой 500. Условные данные, как и весь макет. */
export const KNOWN_INPUT: FixtureInput = {
  serverNone: true,
  canCreate: true,
  keysHref: "/lk/klyuchi",
  answer: { kind: "http", status: 500, body: {} },
};

export type FixtureView = {
  state: "d-oshibka" | "other";
  bar: KeyBar;
  barTitle: string | null;
  createButton: { label: string; kind: "primary" } | null;
  keysLink: { label: string; href: string } | null;
  error: { text: string; role: "alert" } | null;
  /** Ключ в коде — ничего не подставлено, остаётся метка. */
  codeKey: string | null;
  menuCurrent: string;
};

/** Создание удалось, если ответ 2xx и пришёл годный для подстановки ключ — то же правило, что на странице (`keyOk`). Всё остальное — ошибка. */
export function createdKey(answer: CreateAnswer): string | null {
  if (answer.kind !== "http") return null;
  if (answer.status < 200 || answer.status > 299) return null;
  return keyOk(answer.body.key) ? answer.body.key : null;
}

/** Вид экрана после нажатия «Создать ключ» при данном ответе. Ошибка — только когда ключ не создан. */
export function buildView(input: FixtureInput): FixtureView {
  const key = createdKey(input.answer);
  const bar = keyBar({ key, serverNone: input.serverNone, created: key !== null });
  const failed = key === null;
  return {
    state: failed && bar === "none" ? "d-oshibka" : "other",
    bar,
    barTitle: bar === "none" ? MAKET.barTitle : null,
    createButton: bar === "none" && input.canCreate ? { label: MAKET.createLabel, kind: "primary" } : null,
    keysLink: bar !== "filled" && input.keysHref && (bar === "have" || !input.canCreate) ? { label: MAKET.keysLinkLabel, href: input.keysHref } : null,
    // ошибка создания возможна только там, где есть кнопка «Создать ключ»: плашка «Ключа нет» и право администратора
    error: failed && bar === "none" && input.canCreate ? { text: MAKET.errorText, role: "alert" } : null,
    codeKey: key,
    menuCurrent: MAKET.menuCurrent,
  };
}

/** Текст, который «Копировать» положит в буфер в этом состоянии, по языкам: ключа нет, везде метка `ВАШ_КЛЮЧ`. */
export function copiedTexts(view: FixtureView): Record<Lang, string> {
  return Object.fromEntries(LANGS.map((l) => [l.id, copyText(l.id, view.codeKey)])) as Record<Lang, string>;
}

export { PRIMERY_KEY_MARK };
