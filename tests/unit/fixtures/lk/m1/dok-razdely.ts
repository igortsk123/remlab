// Z3918 (план Астры, задача 238, тип А): данные состояния «Инструкция — оглавление открыто» (`dok-razdely`) экрана M1 «Инструкция для программиста» в админке (макет vozdukh/m1; адрес /admin/dokumentaciya).
// От состояния `dok` отличается ОДНИМ: сворачиваемое оглавление «Разделы» на узком экране раскрыто (`<details open>`, стрелка «▴» вместо «▾») — все 16 разделов видны списком, текущий («Быстрый старт») подсвечен.
// Остальной экран тот же: шапка, блок «Ссылка для программиста», карточки «Быстрый старт», «Примеры кода», «Все методы», строка «Дальше — остальные 13 разделов, как в боевой инструкции», пометка макета.
// Три части: известные ВХОДНЫЕ данные (`DOK_INPUT`: адрес ссылки и API, список из 16 разделов, текущий раздел, открыто ли оглавление, методы), чистая сборка вида (`buildDokRazdelyView`) и ОЖИДАЕМЫЙ вид, записанный
// строками макета (`DOK_EXPECTED`). Состояние воспроизводимо: вид зависит только от входных данных — ни часов, ни случайных чисел, ни сети. Страницу и чужие фикстуры файл не трогает: это данные для теста
// (`tests/unit/lk-fixture-m1-dok-razdely.test.ts`) и для будущей реализации состояния (задача типа Б), которая сверяется с этим видом.
// Считается, а не вводится: «остальные 13 разделов» = все разделы минус показанные карточки (16 − 3); стрелка и раскрытость — из `tocOpen`; подсветка — из `current`; адрес методов и в кодовых блоках — из `apiBase`.
// Чего НЕТ: закрытое оглавление (состояние `dok`) и сбой открытия (`dok-oshibka`) — сборка на них отказывает. Весь текст 16 разделов боевой инструкции в макете не показан (13 — «дальше»): здесь только показанные три.
// Данные условные, как в макете («Макет · данные условные»): ключ доступа — заготовка `rl_test_…` (настоящих ключей нет), адрес — из макета; людей, почт и паролей нет. В макете два адреса: ссылка для программиста
// `remont-lab.online/partner/api` и сам API `rem-lab.online/api/partner/v1` — переписано как есть, сверять с боевыми адресами должен тип Б.
// Меню админки (первые строки состояния в izvlecheno.json с признаком menu) — общая оболочка, к состоянию не относится и здесь не описывается.

/** 16 разделов боевой инструкции: 15 заголовков «##» + «Примеры кода» после «Быстрого старта» (макет m1, константа SEC). */
export const DOK_SECTIONS = [
  "Быстрый старт", "Примеры кода", "Все методы", "Подключение и доступ", "Как идёт одна планировка", "Отправить планировку", "Статус планировки", "Продлить тур",
  "Чертёж", "Сообщения на ваш адрес", "Лимит и ограничения", "Ошибки", "Данные и срок хранения", "Проверка связи", "Версии", "Частые вопросы",
] as const;

/** Разделы, у которых в макете есть карточка на странице (первые три); остальные — «дальше». */
export const DOK_SHOWN = ["Быстрый старт", "Примеры кода", "Все методы"] as const;

export type DokMethod = { route: string; what: string };

export type DokInput = {
  /** Ссылка для программиста, без схемы. */
  shareUrl: string;
  /** Общий адрес методов API. */
  apiBase: string;
  sections: readonly string[];
  /** Номер текущего раздела (с 0). */
  current: number;
  /** Оглавление «Разделы» раскрыто. */
  tocOpen: boolean;
  methods: DokMethod[];
};

export type DokPart = { t: "text" | "code" | "b"; v: string };
export type DokBlock =
  | { kind: "p"; parts: DokPart[] }
  | { kind: "pre"; text: string }
  | { kind: "buttons"; labels: string[] }
  | { kind: "methods"; rows: DokMethod[] };

export type DokView = {
  title: string;
  lead: string;
  share: { label: string; url: string; copy: string };
  toc: { summary: string; arrow: "▴" | "▾"; open: boolean; items: { label: string; current: boolean }[] };
  cards: { title: string; blocks: DokBlock[] }[];
  /** Строка после карточек: сколько разделов «дальше». */
  more: string;
  sideToc: { caption: string; items: { label: string; current: boolean }[] };
  footnote: string;
};

const p = (...parts: DokPart[]): DokBlock => ({ kind: "p", parts });
const text = (v: string): DokPart => ({ t: "text", v });
const code = (v: string): DokPart => ({ t: "code", v });
const bold = (v: string): DokPart => ({ t: "b", v });

/** Вид состояния из входных данных. Входные данные не меняет. Закрытое оглавление и негодные входные — отказ с причиной. */
export function buildDokRazdelyView(input: DokInput): DokView {
  if (!input.tocOpen) throw new Error("оглавление закрыто: это состояние dok, не dok-razdely");
  if (input.sections.length <= DOK_SHOWN.length) throw new Error(`разделов ${input.sections.length}: должно быть больше показанных ${DOK_SHOWN.length}`);
  if (new Set(input.sections).size !== input.sections.length) throw new Error("названия разделов повторяются");
  DOK_SHOWN.forEach((s, i) => {
    if (input.sections[i] !== s) throw new Error(`раздел ${i + 1} должен быть «${s}», а не «${input.sections[i]}»`);
  });
  if (!Number.isInteger(input.current) || input.current < 0 || input.current >= input.sections.length) throw new Error(`текущего раздела ${input.current} нет`);
  if (!input.apiBase.startsWith("https://")) throw new Error("адрес методов — только https://");
  if (input.methods.length < 1) throw new Error("список методов пуст");
  const items = input.sections.map((label, i) => ({ label, current: i === input.current }));
  const base = input.apiBase;
  return {
    title: "Инструкция для программиста",
    lead: "Ссылка для программиста — входить не нужно.",
    share: { label: "Ссылка для программиста", url: input.shareUrl, copy: "Копировать ссылку" },
    toc: { summary: "Разделы", arrow: "▴", open: true, items },
    cards: [
      {
        title: "Быстрый старт",
        blocks: [
          p(text("Хватит пяти минут и программы"), code("curl"), text(". Файл с планировкой (JPEG, PNG, WebP, PDF или фото с iPhone) подойдёт любой.")),
          p(
            bold("Шаг 1. Получите доступ для сайта."),
            text("Кабинет партнёра → «Подключение сайта» → «Создать доступ». Новый партнёр получает тестовый доступ"),
            code("rl_test_…"),
            text(". Он показывается один раз, сразу сохраните его."),
          ),
          p(bold("Шаг 2. Проверьте, что доступ работает."), text("Запросите лимит:")),
          { kind: "pre", text: `export API=${base}\nexport KEY=rl_test_…\ncurl "$API/limit" \\\n  -H "Authorization: Bearer $KEY"` },
          p(bold("Шаг 3. Отправьте планировку."), text("Файл и свой номер этой планировки ("), code("externalRef"), text(", любой, но без личных данных):")),
          { kind: "pre", text: `curl -X POST "$API/plans" \\\n  -H "Authorization: Bearer $KEY" \\\n  -F externalRef=flat-1024 \\\n  -F file=@plan.pdf` },
        ],
      },
      {
        title: "Примеры кода",
        blocks: [p(text("Готовые запросы на трёх языках — копируются кнопкой «Копировать».")), { kind: "buttons", labels: ["curl", "Node.js", "Python"] }],
      },
      {
        title: "Все методы",
        blocks: [p(text("Адрес у всех один:"), code(base), text(". Доступ передаётся в заголовке"), code("Authorization")), { kind: "methods", rows: input.methods.map((m) => ({ ...m })) }],
      },
    ],
    more: `Дальше — остальные ${input.sections.length - DOK_SHOWN.length} разделов, как в боевой инструкции`,
    sideToc: { caption: "Разделы", items: items.map((x) => ({ ...x })) },
    footnote: "Макет · данные условные",
  };
}

/** Известные входные данные: оглавление раскрыто, текущий — «Быстрый старт», 7 методов из макета. */
export const DOK_INPUT: DokInput = {
  shareUrl: "remont-lab.online/partner/api",
  apiBase: "https://rem-lab.online/api/partner/v1",
  sections: DOK_SECTIONS,
  current: 0,
  tocOpen: true,
  methods: [
    { route: "GET /limit", what: "Показывает, сколько планировок осталось" },
    { route: "POST /plans", what: "Отправляет планировку" },
    { route: "GET /plans/{id}", what: "Показывает статус планировки и ссылку на 3D-тур" },
    { route: "GET /plans/{id}/vector", what: "Отдаёт чертёж: JSON или SVG" },
    { route: "POST /plans/{id}/extend", what: "Продлевает хранение тура ещё на 365 дней" },
    { route: "POST /ping", what: "Просит у нас пробное сообщение на ваш адрес" },
    { route: "GET /proba, POST /proba", what: "Проверяют связь большими файлами" },
  ],
};

const TOC_ITEMS = DOK_SECTIONS.map((label, i) => ({ label, current: i === 0 }));

/** Ожидаемый вид — строки макета m1, состояние dok-razdely (maket-vse/sverka-en-dannye/izvlecheno.json и maket.html), записаны вручную. */
export const DOK_EXPECTED: DokView = {
  title: "Инструкция для программиста",
  lead: "Ссылка для программиста — входить не нужно.",
  share: { label: "Ссылка для программиста", url: "remont-lab.online/partner/api", copy: "Копировать ссылку" },
  toc: { summary: "Разделы", arrow: "▴", open: true, items: TOC_ITEMS.map((x) => ({ ...x })) },
  cards: [
    {
      title: "Быстрый старт",
      blocks: [
        { kind: "p", parts: [{ t: "text", v: "Хватит пяти минут и программы" }, { t: "code", v: "curl" }, { t: "text", v: ". Файл с планировкой (JPEG, PNG, WebP, PDF или фото с iPhone) подойдёт любой." }] },
        {
          kind: "p",
          parts: [
            { t: "b", v: "Шаг 1. Получите доступ для сайта." },
            { t: "text", v: "Кабинет партнёра → «Подключение сайта» → «Создать доступ». Новый партнёр получает тестовый доступ" },
            { t: "code", v: "rl_test_…" },
            { t: "text", v: ". Он показывается один раз, сразу сохраните его." },
          ],
        },
        { kind: "p", parts: [{ t: "b", v: "Шаг 2. Проверьте, что доступ работает." }, { t: "text", v: "Запросите лимит:" }] },
        { kind: "pre", text: 'export API=https://rem-lab.online/api/partner/v1\nexport KEY=rl_test_…\ncurl "$API/limit" \\\n  -H "Authorization: Bearer $KEY"' },
        { kind: "p", parts: [{ t: "b", v: "Шаг 3. Отправьте планировку." }, { t: "text", v: "Файл и свой номер этой планировки (" }, { t: "code", v: "externalRef" }, { t: "text", v: ", любой, но без личных данных):" }] },
        { kind: "pre", text: 'curl -X POST "$API/plans" \\\n  -H "Authorization: Bearer $KEY" \\\n  -F externalRef=flat-1024 \\\n  -F file=@plan.pdf' },
      ],
    },
    {
      title: "Примеры кода",
      blocks: [{ kind: "p", parts: [{ t: "text", v: "Готовые запросы на трёх языках — копируются кнопкой «Копировать»." }] }, { kind: "buttons", labels: ["curl", "Node.js", "Python"] }],
    },
    {
      title: "Все методы",
      blocks: [
        { kind: "p", parts: [{ t: "text", v: "Адрес у всех один:" }, { t: "code", v: "https://rem-lab.online/api/partner/v1" }, { t: "text", v: ". Доступ передаётся в заголовке" }, { t: "code", v: "Authorization" }] },
        {
          kind: "methods",
          rows: [
            { route: "GET /limit", what: "Показывает, сколько планировок осталось" },
            { route: "POST /plans", what: "Отправляет планировку" },
            { route: "GET /plans/{id}", what: "Показывает статус планировки и ссылку на 3D-тур" },
            { route: "GET /plans/{id}/vector", what: "Отдаёт чертёж: JSON или SVG" },
            { route: "POST /plans/{id}/extend", what: "Продлевает хранение тура ещё на 365 дней" },
            { route: "POST /ping", what: "Просит у нас пробное сообщение на ваш адрес" },
            { route: "GET /proba, POST /proba", what: "Проверяют связь большими файлами" },
          ],
        },
      ],
    },
  ],
  more: "Дальше — остальные 13 разделов, как в боевой инструкции",
  sideToc: { caption: "Разделы", items: TOC_ITEMS.map((x) => ({ ...x })) },
  footnote: "Макет · данные условные",
};
