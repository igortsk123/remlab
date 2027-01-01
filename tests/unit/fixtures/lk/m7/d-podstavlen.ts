// Данные состояния «Ключ подставлен» (d-podstavlen) экрана M7 «Инструкция для программиста» (план Астры №634, тип А). Чистая функция: из входных данных
// инструкции собирает вид экрана (шапка, шаги быстрого старта, полоса «Ключ подставлен», вкладки языков, пример кода, кнопки, список методов, оглавление).
// Без обращений к сети, базе, времени и часовому поясу: один и тот же вход всегда даёт один и тот же вид.
// Источник строк — maket-vse/vozdukh/m7 (состояние d-podstavlen) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ m7, d-podstavlen); всё условное
// («Макет · данные условные»): настоящих людей, ключей, телефонов здесь нет. Главное правило состояния: в примере кода ключ только ЗАКРЫТ плашкой
// (kind «key», masked, без текста) — самого значения ключа нет ни на входе, ни в виде. Страницу и чужие фикстуры файл не трогает.

/** Кусок строки кода: обычный текст, строка в кавычках, комментарий или место ключа (закрытое плашкой — значения у него нет). */
export type M7Part =
  | { kind: "plain" | "string" | "comment"; text: string }
  | { kind: "key"; masked: true; widthPx: number };

/** Строка примера кода; hl — строка подсвечена (команда отправки), пустая строка — parts: []. */
export type M7CodeLine = { hl: boolean; parts: M7Part[] };

export type M7Step = { n: string; title: string; note: string; active: boolean };
export type M7Tab = { label: string; active: boolean };
export type M7Button = { label: string; kind: "primary" | "secondary" };

export type M7DPodstavlenInput = {
  host: string;                       // короткая ссылка на инструкцию без входа
  apiBase: string;                    // адрес API из примера
  file: string;                       // имя файла плана в примере
  externalRef: string;                // номер планировки у клиента в примере
  script: string;                     // имя скачиваемого примера
  pollSec: number;                    // как часто спрашивать статус, секунд
  etaMinutes: readonly [number, number];   // сколько обычно строится тур, минут (верхняя граница 5–20)
  retryCodes: readonly number[];      // коды «повторить позже»
  languages: readonly string[];       // вкладки языков
  activeLanguage: number;             // индекс открытой вкладки
  methods: readonly string[];         // перечень методов в конце
  tocActive: number;                  // индекс выделенного раздела в оглавлении
};

export type M7DPodstavlenView = {
  title: string;
  lead: { before: string; link: string };
  what: { heading: string; text: string };
  quickStart: { heading: string; steps: M7Step[] };
  examples: {
    heading: string;
    tip: string;
    keybar: { mode: "fill"; title: string; note: string; action: string };
    tabs: M7Tab[];
    code: M7CodeLine[];
    buttons: M7Button[];
  };
  methods: { heading: string; text: string };
  toc: { label: string; items: { label: string; active: boolean }[] };
  demo: string;
};

/** Оглавление из макета — 16 разделов (видно только на широком экране: в izvlecheno.json при 375 его нет). */
export const M7_TOC = [
  "Быстрый старт", "Примеры кода", "Все методы", "Подключение и ключи", "Как идёт одна планировка", "Отправить планировку", "Статус планировки", "Продлить тур",
  "Чертёж", "Сообщения на ваш адрес", "Лимит и ограничения", "Ошибки", "Данные и срок хранения", "Проверка связи", "Версии", "Частые вопросы",
] as const;

/** Ширина плашки, которой закрыт ключ в примере кода, px (класс redact в макете). */
export const M7_KEY_MASK_PX = 96;

/** Склонение существительного после числа: one — 1, 21…; few — 2–4, 22–24…; many — 0, 5–20, 25–30…. */
export function plural(n: number, forms: readonly [string, string, string]): string {
  if (!Number.isInteger(n) || n < 0) throw new RangeError(`число должно быть целым от 0: ${String(n)}`);
  const last2 = n % 100;
  const last = n % 10;
  if (last2 >= 11 && last2 <= 14) return forms[2];
  if (last === 1) return forms[0];
  if (last >= 2 && last <= 4) return forms[1];
  return forms[2];
}

/** [429, 503] → «429 и 503»; [429] → «429»; [429, 503, 504] → «429, 503 и 504». */
export function joinAnd(items: readonly (string | number)[]): string {
  const s = items.map(String);
  if (s.length === 0) throw new RangeError("список пуст");
  if (s.length === 1) return s[0]!;
  return `${s.slice(0, -1).join(", ")} и ${s[s.length - 1]!}`;
}

function nonEmpty(value: string, what: string): string {
  if (!value.trim()) throw new RangeError(`${what} пусто`);
  return value;
}

function index(i: number, length: number, what: string): number {
  if (!Number.isInteger(i) || i < 0 || i >= length) throw new RangeError(`${what} вне списка: ${String(i)}`);
  return i;
}

const line = (hl: boolean, ...parts: M7Part[]): M7CodeLine => ({ hl, parts });
const plain = (text: string): M7Part => ({ kind: "plain", text });
const str = (text: string): M7Part => ({ kind: "string", text });
const comment = (text: string): M7Part => ({ kind: "comment", text });

export function buildM7DPodstavlen(input: M7DPodstavlenInput): M7DPodstavlenView {
  nonEmpty(input.host, "ссылка на инструкцию");
  nonEmpty(input.apiBase, "адрес API");
  nonEmpty(input.file, "имя файла");
  nonEmpty(input.externalRef, "номер планировки");
  nonEmpty(input.script, "имя примера");
  if (!Number.isInteger(input.pollSec) || input.pollSec < 1) throw new RangeError(`период опроса — целое от 1 секунды: ${String(input.pollSec)}`);
  const [lo, hi] = input.etaMinutes;
  if (!Number.isInteger(lo) || !Number.isInteger(hi) || lo < 1 || hi < 5 || hi > 20 || lo >= hi) {
    throw new RangeError(`срок «от–до» минут: целые, от ≥ 1, до 5–20 и больше «от»: ${String(lo)}–${String(hi)}`);
  }
  if (input.retryCodes.length === 0 || input.retryCodes.some((c) => !Number.isInteger(c) || c < 100 || c > 599)) throw new RangeError("коды повтора — HTTP 100–599, хотя бы один");
  if (input.languages.length === 0) throw new RangeError("нет ни одного языка");
  input.languages.forEach((l) => nonEmpty(l, "название языка"));
  if (input.methods.length === 0) throw new RangeError("нет ни одного метода");
  input.methods.forEach((m) => nonEmpty(m, "название метода"));
  const activeLanguage = index(input.activeLanguage, input.languages.length, "открытая вкладка");
  const tocActive = index(input.tocActive, M7_TOC.length, "выделенный раздел");

  const every = `Раз в ${input.pollSec} ${plural(input.pollSec, ["секунду", "секунды", "секунд"])}, обычно ${lo}–${hi} минут`;
  const steps: M7Step[] = [
    { n: "1", title: "Отправить планировку", note: "Файл плана → номер задания", active: true },
    { n: "2", title: "Дождаться готовности", note: every, active: false },
    { n: "3", title: "Забрать тур и чертёж", note: "Ссылка на тур и чертёж (SVG)", active: false },
    { n: "4", title: "Если ошибка", note: `Код и подсказка; ${joinAnd(input.retryCodes)} — повторить позже`, active: false },
  ];

  return {
    title: "Инструкция для программиста",
    lead: { before: "Для вашего программиста, ссылка без входа:", link: input.host },
    what: { heading: "Что это", text: "Вы отправляете планировку — мы строим 3D-тур." },
    quickStart: { heading: "Быстрый старт", steps },
    examples: {
      heading: "Примеры кода",
      tip: `Запуск: bash ${input.script} ${input.file} ${input.externalRef}. Нужны curl и jq.`,
      keybar: { mode: "fill", title: "Ключ подставлен", note: "· до закрытия вкладки", action: "Убрать ключ" },
      tabs: input.languages.map((label, i) => ({ label, active: i === activeLanguage })),
      code: [
        line(false, comment("# Шаг 1 — отправить планировку; ответ — номер задания")),
        line(false, plain("API="), str(`"${input.apiBase}"`)),
        line(false, plain("KEY="), str('"'), { kind: "key", masked: true, widthPx: M7_KEY_MASK_PX }, str('"')),
        line(false),
        line(true, plain("curl -s -X POST "), str('"$API/plans"'), plain(" \\")),
        line(true, plain("  -H "), str('"Authorization: Bearer $KEY"'), plain(" \\")),
        line(true, plain("  -F "), str(`"file=@${input.file}"`), plain(" -F "), str(`"externalRef=${input.externalRef}"`)),
        line(false),
        line(false, comment(`# Шаг 2 — спрашиваем статус раз в ${input.pollSec} ${plural(input.pollSec, ["секунду", "секунды", "секунд"])}`)),
        line(false, plain("curl -s -H "), str('"Authorization: Bearer $KEY"'), plain(" "), str('"$API/plans/$ID"')),
      ],
      buttons: [
        { label: "Копировать", kind: "primary" },
        { label: `Скачать ${input.script}`, kind: "secondary" },
        { label: "Все языки · .zip", kind: "secondary" },
      ],
    },
    methods: { heading: "Все методы", text: `${input.methods.join(", ")}.` },
    toc: { label: "Разделы", items: M7_TOC.map((label, i) => ({ label, active: i === tocActive })) },
    demo: "Макет · данные условные",
  };
}

/** Входные данные состояния из макета: пример на cURL, опрос раз в 30 секунд, тур за 4–10 минут, повтор при 429 и 503, открыт раздел «Примеры кода». */
export const M7_D_PODSTAVLEN_INPUT: M7DPodstavlenInput = {
  host: "rem-lab.online/partner/api",
  apiBase: "https://api.rem-lab.online/partner/v1",
  file: "plan.pdf",
  externalRef: "flat-1024",
  script: "primer.sh",
  pollSec: 30,
  etaMinutes: [4, 10],
  retryCodes: [429, 503],
  languages: ["cURL", "Python", "JavaScript", "PHP", "C#"],
  activeLanguage: 0,
  methods: ["Отправить", "статус", "продлить", "чертёж", "лимит", "проверка связи"],
  tocActive: 1,
};

/** Ожидаемый вид — ЛИТЕРАЛ из макета (не вычисляется функцией): с ним сверяется результат buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT). */
export const M7_D_PODSTAVLEN_EXPECTED: M7DPodstavlenView = {
  title: "Инструкция для программиста",
  lead: { before: "Для вашего программиста, ссылка без входа:", link: "rem-lab.online/partner/api" },
  what: { heading: "Что это", text: "Вы отправляете планировку — мы строим 3D-тур." },
  quickStart: {
    heading: "Быстрый старт",
    steps: [
      { n: "1", title: "Отправить планировку", note: "Файл плана → номер задания", active: true },
      { n: "2", title: "Дождаться готовности", note: "Раз в 30 секунд, обычно 4–10 минут", active: false },
      { n: "3", title: "Забрать тур и чертёж", note: "Ссылка на тур и чертёж (SVG)", active: false },
      { n: "4", title: "Если ошибка", note: "Код и подсказка; 429 и 503 — повторить позже", active: false },
    ],
  },
  examples: {
    heading: "Примеры кода",
    tip: "Запуск: bash primer.sh plan.pdf flat-1024. Нужны curl и jq.",
    keybar: { mode: "fill", title: "Ключ подставлен", note: "· до закрытия вкладки", action: "Убрать ключ" },
    tabs: [
      { label: "cURL", active: true },
      { label: "Python", active: false },
      { label: "JavaScript", active: false },
      { label: "PHP", active: false },
      { label: "C#", active: false },
    ],
    code: [
      { hl: false, parts: [{ kind: "comment", text: "# Шаг 1 — отправить планировку; ответ — номер задания" }] },
      { hl: false, parts: [{ kind: "plain", text: "API=" }, { kind: "string", text: '"https://api.rem-lab.online/partner/v1"' }] },
      { hl: false, parts: [{ kind: "plain", text: "KEY=" }, { kind: "string", text: '"' }, { kind: "key", masked: true, widthPx: 96 }, { kind: "string", text: '"' }] },
      { hl: false, parts: [] },
      { hl: true, parts: [{ kind: "plain", text: "curl -s -X POST " }, { kind: "string", text: '"$API/plans"' }, { kind: "plain", text: " \\" }] },
      { hl: true, parts: [{ kind: "plain", text: "  -H " }, { kind: "string", text: '"Authorization: Bearer $KEY"' }, { kind: "plain", text: " \\" }] },
      { hl: true, parts: [{ kind: "plain", text: "  -F " }, { kind: "string", text: '"file=@plan.pdf"' }, { kind: "plain", text: " -F " }, { kind: "string", text: '"externalRef=flat-1024"' }] },
      { hl: false, parts: [] },
      { hl: false, parts: [{ kind: "comment", text: "# Шаг 2 — спрашиваем статус раз в 30 секунд" }] },
      { hl: false, parts: [{ kind: "plain", text: "curl -s -H " }, { kind: "string", text: '"Authorization: Bearer $KEY"' }, { kind: "plain", text: " " }, { kind: "string", text: '"$API/plans/$ID"' }] },
    ],
    buttons: [
      { label: "Копировать", kind: "primary" },
      { label: "Скачать primer.sh", kind: "secondary" },
      { label: "Все языки · .zip", kind: "secondary" },
    ],
  },
  methods: { heading: "Все методы", text: "Отправить, статус, продлить, чертёж, лимит, проверка связи." },
  toc: {
    label: "Разделы",
    items: [
      { label: "Быстрый старт", active: false },
      { label: "Примеры кода", active: true },
      { label: "Все методы", active: false },
      { label: "Подключение и ключи", active: false },
      { label: "Как идёт одна планировка", active: false },
      { label: "Отправить планировку", active: false },
      { label: "Статус планировки", active: false },
      { label: "Продлить тур", active: false },
      { label: "Чертёж", active: false },
      { label: "Сообщения на ваш адрес", active: false },
      { label: "Лимит и ограничения", active: false },
      { label: "Ошибки", active: false },
      { label: "Данные и срок хранения", active: false },
      { label: "Проверка связи", active: false },
      { label: "Версии", active: false },
      { label: "Частые вопросы", active: false },
    ],
  },
  demo: "Макет · данные условные",
};
