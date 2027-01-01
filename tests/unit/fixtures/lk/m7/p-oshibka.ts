// Z3128 (план Астры №622, тип А, экран M7 «Подписка», состояние p-oshibka — «подписка не загрузилась»).
// Данные состояния для тестов: входные данные → ожидаемый вид экрана. Чистая функция, ни базы, ни сети, ни часов; ничего не читает с диска.
// Строки — из макета `maket-vse/vozdukh/m7` (блок P_OSH) и перечня `sverka-en-dannye/izvlecheno.json` (ключ m7, состояние p-oshibka):
// меню кабинета, заголовок, лид, окно ошибки с кнопкой «Повторить», пометка «Макет · данные условные». Компания и человек — условные, как в макете.
// Счётчиков у состояния нет: подписка не загрузилась, поэтому ни статуса, ни суммы, ни даты показывать нельзя (`counters: null`), а не «0».

/** Что пошло не так при загрузке подписки. Пользователю причина не показывается — экран для всех причин один (см. тест). */
export type LoadCause = "network" | "server" | "timeout";

export type PoshibkaInput = {
  screen: "m7";
  state: "p-oshibka";
  /** Условная компания и человек из макета: реальных людей в данных нет. */
  company: string;
  person: { name: string; role: string };
  /** Загруженная подписка: в состоянии «ошибка» её нет. */
  subscription: null;
  loadError: { cause: LoadCause };
};

export type MenuGroup = { title: string; items: { label: string; current?: true }[] };

export type PoshibkaView = {
  screen: "m7";
  state: "p-oshibka";
  menu: MenuGroup[];
  account: { company: string; person: string; logout: string };
  heading: string;
  lead: string;
  /** Окно ошибки: что случилось, что делать, кнопка. */
  errorBox: { title: string; hint: string; retryLabel: string };
  /** Счётчики подписки: у состояния «ошибка» их нет. */
  counters: null;
  empty: false;
  error: true;
  note: string;
};

/** Меню кабинета в порядке макета; «Подписка» — текущий пункт. */
const MENU: MenuGroup[] = [
  { title: "Работа", items: [{ label: "Задания" }, { label: "Подключение сайта" }, { label: "Компания" }] },
  {
    title: "Деньги",
    items: [
      { label: "Лимит" },
      { label: "История" },
      { label: "Отчёт" },
      { label: "Возврат остатка" },
      { label: "Отчёт для акта" },
      { label: "Месячный акт" },
      { label: "Подписка", current: true },
      { label: "Доход по ссылкам" },
    ],
  },
  { title: "Справка", items: [{ label: "Инструкция для программиста" }, { label: "Проверка подключения" }] },
];

export const P_OSHIBKA_INPUT: PoshibkaInput = {
  screen: "m7",
  state: "p-oshibka",
  company: "ООО «Мебель-Юг» (условно)",
  person: { name: "Анна К.", role: "администратор" },
  subscription: null,
  loadError: { cause: "network" },
};

/** Собрать вид состояния из входных данных. Вход не из этого состояния (подписка загрузилась, другой экран или состояние, причина неизвестна) — ошибка, а не молчаливая подмена. */
export function buildPOshibka(input: PoshibkaInput): PoshibkaView {
  if (input.screen !== "m7" || input.state !== "p-oshibka") throw new Error(`фикстура m7/p-oshibka получила ${input.screen}/${input.state}`);
  if (input.subscription !== null) throw new Error("состояние p-oshibka: подписка не должна быть загружена");
  if (!(["network", "server", "timeout"] as const).includes(input.loadError.cause)) throw new Error("состояние p-oshibka: неизвестная причина ошибки");
  return {
    screen: "m7",
    state: "p-oshibka",
    menu: MENU.map((g) => ({ title: g.title, items: g.items.map((i) => ({ ...i })) })),
    account: { company: input.company, person: `${input.person.name} · ${input.person.role} ·`, logout: "Выйти" },
    heading: "Подписка",
    lead: "Счёт каждый месяц — без повторного оформления.",
    errorBox: { title: "Подписка не загрузилась.", hint: "Проверьте соединение.", retryLabel: "Повторить" },
    counters: null,
    empty: false,
    error: true,
    note: "Макет · данные условные",
  };
}

/** Ожидаемый вид — отдельным литералом (не вызовом функции): тест сверяет функцию с ним. */
export const P_OSHIBKA_EXPECTED: PoshibkaView = {
  screen: "m7",
  state: "p-oshibka",
  menu: [
    { title: "Работа", items: [{ label: "Задания" }, { label: "Подключение сайта" }, { label: "Компания" }] },
    {
      title: "Деньги",
      items: [
        { label: "Лимит" },
        { label: "История" },
        { label: "Отчёт" },
        { label: "Возврат остатка" },
        { label: "Отчёт для акта" },
        { label: "Месячный акт" },
        { label: "Подписка", current: true },
        { label: "Доход по ссылкам" },
      ],
    },
    { title: "Справка", items: [{ label: "Инструкция для программиста" }, { label: "Проверка подключения" }] },
  ],
  account: { company: "ООО «Мебель-Юг» (условно)", person: "Анна К. · администратор ·", logout: "Выйти" },
  heading: "Подписка",
  lead: "Счёт каждый месяц — без повторного оформления.",
  errorBox: { title: "Подписка не загрузилась.", hint: "Проверьте соединение.", retryLabel: "Повторить" },
  counters: null,
  empty: false,
  error: true,
  note: "Макет · данные условные",
};
