// Z3134 (план Астры №640, тип А, экран M7 «Проверка подключения», состояние v-start — «старт: ничего ещё не сделано»).
// Данные состояния для тестов: входные данные → ожидаемый вид экрана. Чистая функция, ни базы, ни сети, ни часов; ничего не читает с диска.
// Строки — из макета `maket-vse/vozdukh/m7` (функция V, вариант V_START) и `sverka-en-dannye/izvlecheno.json` (ключ m7, состояние v-start).
// Компания «ООО «Ромашка»», компания и человек в меню — условные, как в макете; файлов, номеров планировок и ответов сервера в этом состоянии нет.

export type VStartInput = {
  screen: "m7";
  state: "v-start";
  /** Компания, от имени которой идёт проверка (условная). */
  checkAs: string;
  company: string;
  person: { name: string; role: string };
  /** Всё, что появляется после первых действий, — в этом состоянии пусто (иначе это v-otvety / v-oshibka). */
  limitAnswer: null;
  pickedFile: null;
  uploadAnswer: null;
  status: null;
  tourUrl: null;
};

export type MenuGroup = { title: string; items: { label: string; current?: true }[] };
export type Button = { label: string; primary: boolean; enabled: boolean };
export type Field = { label: string; tip?: string; placeholder?: string };
export type Step = { num: 1 | 2 | 3 | 4; title: string; fields: Field[]; buttons: Button[]; texts: string[]; answer: null };

export type VStartView = {
  screen: "m7";
  state: "v-start";
  menu: MenuGroup[];
  account: { company: string; person: string; logout: string };
  heading: string;
  lead: string;
  checkingAs: { label: string; company: string };
  steps: Step[];
  /** Счётчики состояния: четыре шага, пять кнопок, из них доступны две (первая и выбор файла). */
  counters: { steps: number; buttons: number; enabledButtons: number; disabledButtons: number };
  empty: true;
  error: false;
  note: string;
};

const MENU_GROUPS: MenuGroup[] = [
  { title: "Работа", items: [{ label: "Задания" }, { label: "Подключение сайта" }, { label: "Компания" }] },
  {
    title: "Деньги",
    items: [{ label: "Лимит" }, { label: "История" }, { label: "Отчёт" }, { label: "Возврат остатка" }, { label: "Отчёт для акта" }, { label: "Месячный акт" }, { label: "Подписка" }, { label: "Доход по ссылкам" }],
  },
  { title: "Справка", items: [{ label: "Инструкция для программиста" }, { label: "Проверка подключения", current: true }] },
];

export const V_START_INPUT: VStartInput = {
  screen: "m7",
  state: "v-start",
  checkAs: "ООО «Ромашка»",
  company: "ООО «Мебель-Юг» (условно)",
  person: { name: "Анна К.", role: "администратор" },
  limitAnswer: null,
  pickedFile: null,
  uploadAnswer: null,
  status: null,
  tourUrl: null,
};

const btn = (label: string, primary: boolean, enabled: boolean): Button => ({ label, primary, enabled });

/** Собрать вид состояния из входных данных. Вход не из этого состояния (есть ответ остатка, файл, ответ загрузки, статус, ссылка на тур; другой экран/состояние) — ошибка, а не молчаливая подмена. */
export function buildVStart(input: VStartInput): VStartView {
  if (input.screen !== "m7" || input.state !== "v-start") throw new Error(`фикстура m7/v-start получила ${input.screen}/${input.state}`);
  const filled = (["limitAnswer", "pickedFile", "uploadAnswer", "status", "tourUrl"] as const).filter((k) => input[k] !== null);
  if (filled.length > 0) throw new Error(`состояние v-start: ${filled.join(", ")} должны быть пусты (иначе это v-otvety или v-oshibka)`);
  const steps: Step[] = [
    { num: 1, title: "Остаток", fields: [], buttons: [btn("Остаток", true, true)], texts: [], answer: null },
    {
      num: 2,
      title: "Загрузить планировку",
      fields: [{ label: "Файл", tip: "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone)." }, { label: "Номер · необязательно", placeholder: "проверка-<время>" }],
      buttons: [btn("Выбрать файл или фото", false, true), btn("Загрузить планировку", false, false)],   // загрузка закрыта, пока файл не выбран
      texts: [],
      answer: null,
    },
    { num: 3, title: "Статус", fields: [], buttons: [btn("Статус", false, false)], texts: ["Сначала загрузите планировку."], answer: null },
    { num: 4, title: "Открыть тур", fields: [], buttons: [btn("Открыть тур", false, false)], texts: ["Станет активной, когда статус — «Готово»."], answer: null },
  ];
  const all = steps.flatMap((s) => s.buttons);
  return {
    screen: "m7",
    state: "v-start",
    menu: MENU_GROUPS.map((g) => ({ title: g.title, items: g.items.map((i) => ({ ...i })) })),
    account: { company: input.company, person: `${input.person.name} · ${input.person.role} ·`, logout: "Выйти" },
    heading: "Проверка подключения",
    lead: "Только на тест-сайте. Запросы идут через настоящий API.",
    checkingAs: { label: "Проверяем от имени", company: input.checkAs },
    steps,
    counters: { steps: steps.length, buttons: all.length, enabledButtons: all.filter((b) => b.enabled).length, disabledButtons: all.filter((b) => !b.enabled).length },
    empty: true,
    error: false,
    note: "Макет · данные условные",
  };
}

/** Ожидаемый вид — отдельным литералом (не вызовом функции): тест сверяет функцию с ним. */
export const V_START_EXPECTED: VStartView = {
  screen: "m7",
  state: "v-start",
  menu: [
    { title: "Работа", items: [{ label: "Задания" }, { label: "Подключение сайта" }, { label: "Компания" }] },
    {
      title: "Деньги",
      items: [{ label: "Лимит" }, { label: "История" }, { label: "Отчёт" }, { label: "Возврат остатка" }, { label: "Отчёт для акта" }, { label: "Месячный акт" }, { label: "Подписка" }, { label: "Доход по ссылкам" }],
    },
    { title: "Справка", items: [{ label: "Инструкция для программиста" }, { label: "Проверка подключения", current: true }] },
  ],
  account: { company: "ООО «Мебель-Юг» (условно)", person: "Анна К. · администратор ·", logout: "Выйти" },
  heading: "Проверка подключения",
  lead: "Только на тест-сайте. Запросы идут через настоящий API.",
  checkingAs: { label: "Проверяем от имени", company: "ООО «Ромашка»" },
  steps: [
    { num: 1, title: "Остаток", fields: [], buttons: [{ label: "Остаток", primary: true, enabled: true }], texts: [], answer: null },
    {
      num: 2,
      title: "Загрузить планировку",
      fields: [{ label: "Файл", tip: "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone)." }, { label: "Номер · необязательно", placeholder: "проверка-<время>" }],
      buttons: [
        { label: "Выбрать файл или фото", primary: false, enabled: true },
        { label: "Загрузить планировку", primary: false, enabled: false },
      ],
      texts: [],
      answer: null,
    },
    { num: 3, title: "Статус", fields: [], buttons: [{ label: "Статус", primary: false, enabled: false }], texts: ["Сначала загрузите планировку."], answer: null },
    { num: 4, title: "Открыть тур", fields: [], buttons: [{ label: "Открыть тур", primary: false, enabled: false }], texts: ["Станет активной, когда статус — «Готово»."], answer: null },
  ],
  counters: { steps: 4, buttons: 5, enabledButtons: 2, disabledButtons: 3 },
  empty: true,
  error: false,
  note: "Макет · данные условные",
};
