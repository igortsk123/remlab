// Z3275 (план Астры, задача 187, тип А): данные состояния «Ошибка списка» (`lk-oshibka`) экрана M9b «Подключение сайта» в кабинете партнёра (макет vozdukh/m9b; адрес /lk/klyuchi).
// Три части: известные ВХОДНЫЕ данные (`OSHIBKA_INPUT` — как закончилась загрузка списка сайтов), чистая сборка вида (`buildOshibkaView`) и ОЖИДАЕМЫЙ вид, записанный строками макета
// (`OSHIBKA_EXPECTED`). Состояние воспроизводимо: вид зависит только от входных данных — ни часов, ни случайных чисел, ни сети. Страницу и чужие фикстуры файл не трогает: это данные для теста
// (`tests/unit/lk-fixture-m9b-lk-oshibka.test.ts`) и для будущей реализации состояния (задача типа Б), которая сверяется с этим видом.
// Что видит партнёр: шапка («Подключение сайта» и подпись), красная плашка-предупреждение (жирная фраза «Список не загрузился.» и обычная «Окно на сайтах работает как раньше.») и кнопка «Обновить».
// Чего НЕТ: таблицы сайтов и их счётчика («3 сайта»), пустого состояния («Сайтов пока нет») и нижней строки «Сайты меняет администратор RemLab» с кнопкой «Написать в чат» — в макете их под ошибкой нет.
// Причина сбоя (сервер, связь, время, разбор ответа) партнёру не показывается: текст один для всех причин, без кодов и технических слов.
// Данные условные, как в макете («Макет · данные условные»): ни людей, ни почт, ни ключей, ни настоящих адресов. Меню кабинета (общая оболочка) к состоянию не относится и здесь не описывается.

/** Роли, которым доступен экран M9b (реестр e2e/fixtures/lk-screens.json, m9b): вид для всех троих один. */
export const OSHIBKA_ROLES = ["owner", "company_admin", "programmer"] as const;
export type OshibkaRole = (typeof OSHIBKA_ROLES)[number];

/** Чем кончилась загрузка списка: ответ сервера с ошибкой, нет связи, не дождались, ответ не по договору. */
export const OSHIBKA_REASONS = ["server", "network", "timeout", "bad-response"] as const;
export type OshibkaReason = (typeof OSHIBKA_REASONS)[number];

export type OshibkaInput = {
  role: OshibkaRole;
  /** Загрузка списка сайтов закончилась неудачей; успешная загрузка — другое состояние (`lk-spisok` или `lk-pusto`), здесь не собирается. */
  load: { ok: false; reason: OshibkaReason };
};

export type OshibkaView = {
  title: string;
  lead: string;
  /** Плашка-ошибка (`role="alert"`): жирная фраза и пояснение. */
  alert: { lead: string; rest: string };
  /** Кнопка повторной загрузки. */
  retry: { label: string };
  /** Что под плашкой: ничего из обычного вида — ни таблицы, ни счётчика, ни пустого состояния, ни нижней строки. */
  sites: null;
  count: null;
  empty: null;
  footer: null;
  /** Пометка макета внизу страницы. */
  footnote: string;
};

/** Вид состояния из входных данных. Входные данные не меняет; причина сбоя на вид не влияет. */
export function buildOshibkaView(input: OshibkaInput): OshibkaView {
  if (!(OSHIBKA_ROLES as readonly string[]).includes(input.role)) throw new Error(`роль «${input.role}» экран «Подключение сайта» не видит`);
  if (input.load.ok !== false) throw new Error("ошибка списка собирается только из неудачной загрузки");
  if (!(OSHIBKA_REASONS as readonly string[]).includes(input.load.reason)) throw new Error(`причина «${input.load.reason}» неизвестна`);
  return {
    title: "Подключение сайта",
    lead: "Где открывается окно с квартирой.",
    alert: { lead: "Список не загрузился.", rest: "Окно на сайтах работает как раньше." },
    retry: { label: "Обновить" },
    sites: null,
    count: null,
    empty: null,
    footer: null,
    footnote: "Макет · данные условные",
  };
}

/** Известные входные данные состояния: владелец открыл «Подключение сайта», список не загрузился (сервер ответил ошибкой). */
export const OSHIBKA_INPUT: OshibkaInput = { role: "owner", load: { ok: false, reason: "server" } };

/** Ожидаемый вид — строки макета m9b, состояние lk-oshibka (maket-vse/sverka-en-dannye/izvlecheno.json), записаны вручную. */
export const OSHIBKA_EXPECTED: OshibkaView = {
  title: "Подключение сайта",
  lead: "Где открывается окно с квартирой.",
  alert: { lead: "Список не загрузился.", rest: "Окно на сайтах работает как раньше." },
  retry: { label: "Обновить" },
  sites: null,
  count: null,
  empty: null,
  footer: null,
  footnote: "Макет · данные условные",
};
