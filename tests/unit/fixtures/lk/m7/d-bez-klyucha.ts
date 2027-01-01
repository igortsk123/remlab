// Z3131 (план Астры №631, тип А, экран M7 «Инструкция для программиста», состояние d-bez-klyucha — «ключа нет»).
// Данные состояния для тестов: входные данные → ожидаемый вид экрана. Чистая функция, ни базы, ни сети, ни часов; ничего не читает с диска.
// Строки — из макета `maket-vse/vozdukh/m7` (функция DOC, режим none) и `sverka-en-dannye/izvlecheno.json` (ключ m7, состояние d-bez-klyucha).
// В примере кода вместо ключа — метка «ВАШ_КЛЮЧ»: настоящего ключа в данных нет и быть не может. Компания и человек — условные, как в макете.

export type DBezKlyuchaInput = {
  screen: "m7";
  state: "d-bez-klyucha";
  company: string;
  person: { name: string; role: string };
  /** Ключи компании: в этом состоянии их нет. */
  keys: string[];
  /** Ошибка создания ключа: в этом состоянии её нет (с ошибкой — состояние d-oshibka). */
  keyError: string | null;
  /** Открытая вкладка примера: в макете раскрыт только cURL, других текстов примера у нас нет. */
  language: "cURL";
  docUrl: string;
};

export type MenuGroup = { title: string; items: { label: string; current?: true }[] };
export type CodeLine = { text: string; highlight?: true };

export type DBezKlyuchaView = {
  screen: "m7";
  state: "d-bez-klyucha";
  menu: MenuGroup[];
  account: { company: string; person: string; logout: string };
  heading: string;
  lead: string;
  docUrl: string;
  toc: { title: string; items: string[]; current: string };
  what: { title: string; text: string };
  quickStart: { title: string; steps: { num: string; title: string; hint: string }[]; activeStep: string };
  examples: {
    title: string;
    tip: string;
    keyBar: { mode: "none"; text: string; action: { label: string; primary: true }; error: null };
    tabs: { labels: string[]; active: string };
    code: CodeLine[];
    actions: { label: string; primary: boolean }[];
  };
  methods: { title: string; text: string };
  /** Счётчики состояния: ключей нет — 0; остальное — размеры списков на экране. */
  counters: { keys: 0; steps: number; languages: number; sections: number };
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
  { title: "Справка", items: [{ label: "Инструкция для программиста", current: true }, { label: "Проверка подключения" }] },
];

const SECTIONS = ["Быстрый старт", "Примеры кода", "Все методы", "Подключение и ключи", "Как идёт одна планировка", "Отправить планировку", "Статус планировки", "Продлить тур", "Чертёж", "Сообщения на ваш адрес", "Лимит и ограничения", "Ошибки", "Данные и срок хранения", "Проверка связи", "Версии", "Частые вопросы"];
const STEPS = [
  { num: "1", title: "Отправить планировку", hint: "Файл плана → номер задания" },
  { num: "2", title: "Дождаться готовности", hint: "Раз в 30 секунд, обычно 4–10 минут" },
  { num: "3", title: "Забрать тур и чертёж", hint: "Ссылка на тур и чертёж (SVG)" },
  { num: "4", title: "Если ошибка", hint: "Код и подсказка; 429 и 503 — повторить позже" },
];
const LANGUAGES = ["cURL", "Python", "JavaScript", "PHP", "C#"];

export const KEY_PLACEHOLDER = "ВАШ_КЛЮЧ";
/** Пример на cURL: выделены три строки отправки планировки. Ключ — только метка. */
const CODE: CodeLine[] = [
  { text: "# Шаг 1 — отправить планировку; ответ — номер задания" },
  { text: 'API="https://api.rem-lab.online/partner/v1"' },
  { text: `KEY="${KEY_PLACEHOLDER}"` },
  { text: "" },
  { text: 'curl -s -X POST "$API/plans" \\', highlight: true },
  { text: '  -H "Authorization: Bearer $KEY" \\', highlight: true },
  { text: '  -F "file=@plan.pdf" -F "externalRef=flat-1024"', highlight: true },
  { text: "" },
  { text: "# Шаг 2 — спрашиваем статус раз в 30 секунд" },
  { text: 'curl -s -H "Authorization: Bearer $KEY" "$API/plans/$ID"' },
];

export const D_BEZ_KLYUCHA_INPUT: DBezKlyuchaInput = {
  screen: "m7",
  state: "d-bez-klyucha",
  company: "ООО «Мебель-Юг» (условно)",
  person: { name: "Анна К.", role: "администратор" },
  keys: [],
  keyError: null,
  language: "cURL",
  docUrl: "rem-lab.online/partner/api",
};

/** Собрать вид состояния из входных данных. Вход не из этого состояния (ключи есть, есть ошибка создания, другой экран/состояние/язык) — ошибка, а не молчаливая подмена. */
export function buildDBezKlyucha(input: DBezKlyuchaInput): DBezKlyuchaView {
  if (input.screen !== "m7" || input.state !== "d-bez-klyucha") throw new Error(`фикстура m7/d-bez-klyucha получила ${input.screen}/${input.state}`);
  if (input.keys.length !== 0) throw new Error("состояние d-bez-klyucha: ключей быть не должно");
  if (input.keyError !== null) throw new Error("состояние d-bez-klyucha: ошибки создания ключа нет (с ошибкой — d-oshibka)");
  if (input.language !== "cURL") throw new Error("состояние d-bez-klyucha: пример есть только на cURL");
  return {
    screen: "m7",
    state: "d-bez-klyucha",
    menu: MENU_GROUPS.map((g) => ({ title: g.title, items: g.items.map((i) => ({ ...i })) })),
    account: { company: input.company, person: `${input.person.name} · ${input.person.role} ·`, logout: "Выйти" },
    heading: "Инструкция для программиста",
    lead: "Для вашего программиста, ссылка без входа:",
    docUrl: input.docUrl,
    toc: { title: "Разделы", items: [...SECTIONS], current: "Примеры кода" },
    what: { title: "Что это", text: "Вы отправляете планировку — мы строим 3D-тур." },
    quickStart: { title: "Быстрый старт", steps: STEPS.map((s) => ({ ...s })), activeStep: "1" },
    examples: {
      title: "Примеры кода",
      tip: "Запуск: bash primer.sh plan.pdf flat-1024. Нужны curl и jq.",
      keyBar: { mode: "none", text: "Ключа нет", action: { label: "Создать ключ", primary: true }, error: null },
      tabs: { labels: [...LANGUAGES], active: input.language },
      code: CODE.map((l) => ({ ...l })),
      actions: [
        { label: "Копировать", primary: false },          // без ключа «Копировать» не главная кнопка: главная — «Создать ключ»
        { label: "Скачать primer.sh", primary: false },
        { label: "Все языки · .zip", primary: false },
      ],
    },
    methods: { title: "Все методы", text: "Отправить, статус, продлить, чертёж, лимит, проверка связи." },
    counters: { keys: 0, steps: STEPS.length, languages: LANGUAGES.length, sections: SECTIONS.length },
    empty: true,
    error: false,
    note: "Макет · данные условные",
  };
}

/** Ожидаемый вид — отдельным литералом (не вызовом функции): тест сверяет функцию с ним. */
export const D_BEZ_KLYUCHA_EXPECTED: DBezKlyuchaView = {
  screen: "m7",
  state: "d-bez-klyucha",
  menu: [
    { title: "Работа", items: [{ label: "Задания" }, { label: "Подключение сайта" }, { label: "Компания" }] },
    {
      title: "Деньги",
      items: [{ label: "Лимит" }, { label: "История" }, { label: "Отчёт" }, { label: "Возврат остатка" }, { label: "Отчёт для акта" }, { label: "Месячный акт" }, { label: "Подписка" }, { label: "Доход по ссылкам" }],
    },
    { title: "Справка", items: [{ label: "Инструкция для программиста", current: true }, { label: "Проверка подключения" }] },
  ],
  account: { company: "ООО «Мебель-Юг» (условно)", person: "Анна К. · администратор ·", logout: "Выйти" },
  heading: "Инструкция для программиста",
  lead: "Для вашего программиста, ссылка без входа:",
  docUrl: "rem-lab.online/partner/api",
  toc: {
    title: "Разделы",
    items: ["Быстрый старт", "Примеры кода", "Все методы", "Подключение и ключи", "Как идёт одна планировка", "Отправить планировку", "Статус планировки", "Продлить тур", "Чертёж", "Сообщения на ваш адрес", "Лимит и ограничения", "Ошибки", "Данные и срок хранения", "Проверка связи", "Версии", "Частые вопросы"],
    current: "Примеры кода",
  },
  what: { title: "Что это", text: "Вы отправляете планировку — мы строим 3D-тур." },
  quickStart: {
    title: "Быстрый старт",
    steps: [
      { num: "1", title: "Отправить планировку", hint: "Файл плана → номер задания" },
      { num: "2", title: "Дождаться готовности", hint: "Раз в 30 секунд, обычно 4–10 минут" },
      { num: "3", title: "Забрать тур и чертёж", hint: "Ссылка на тур и чертёж (SVG)" },
      { num: "4", title: "Если ошибка", hint: "Код и подсказка; 429 и 503 — повторить позже" },
    ],
    activeStep: "1",
  },
  examples: {
    title: "Примеры кода",
    tip: "Запуск: bash primer.sh plan.pdf flat-1024. Нужны curl и jq.",
    keyBar: { mode: "none", text: "Ключа нет", action: { label: "Создать ключ", primary: true }, error: null },
    tabs: { labels: ["cURL", "Python", "JavaScript", "PHP", "C#"], active: "cURL" },
    code: [
      { text: "# Шаг 1 — отправить планировку; ответ — номер задания" },
      { text: 'API="https://api.rem-lab.online/partner/v1"' },
      { text: 'KEY="ВАШ_КЛЮЧ"' },
      { text: "" },
      { text: 'curl -s -X POST "$API/plans" \\', highlight: true },
      { text: '  -H "Authorization: Bearer $KEY" \\', highlight: true },
      { text: '  -F "file=@plan.pdf" -F "externalRef=flat-1024"', highlight: true },
      { text: "" },
      { text: "# Шаг 2 — спрашиваем статус раз в 30 секунд" },
      { text: 'curl -s -H "Authorization: Bearer $KEY" "$API/plans/$ID"' },
    ],
    actions: [
      { label: "Копировать", primary: false },
      { label: "Скачать primer.sh", primary: false },
      { label: "Все языки · .zip", primary: false },
    ],
  },
  methods: { title: "Все методы", text: "Отправить, статус, продлить, чертёж, лимит, проверка связи." },
  counters: { keys: 0, steps: 4, languages: 5, sections: 16 },
  empty: true,
  error: false,
  note: "Макет · данные условные",
};
