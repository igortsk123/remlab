// Данные состояния «Ошибка ответов» экрана M7 «Проверка подключения» (план Астры №646, тип А, состояние v-oshibka). Чистая функция: из входных данных
// проверки собирает вид экрана (четыре шага, ответы-ошибки, кнопки и их доступность). Без обращений к сети, базе, времени и часовому поясу — один и тот же
// вход всегда даёт один и тот же вид.
// Источник строк — maket-vse/vozdukh/m7 (состояние v-oshibka, константа V_OSH) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ m7, v-oshibka); компания и числа —
// из макета, они условные («Макет · данные условные»): настоящих людей, ключей, телефонов и ссылок здесь нет. Страницу и чужие фикстуры файл не трогает.

/** Коды ошибок API, которые макет показывает человеческой фразой; HTTP-статус — тот, что приходит вместе с кодом. */
export type M7ErrorCode = "company_stopped" | "ref_conflict";

export const M7_ERRORS: Record<M7ErrorCode, { status: number; text: string }> = {
  company_stopped: { status: 403, text: "Работа с компанией остановлена — новые планировки не принимаются." },
  ref_conflict: { status: 409, text: "Этот номер уже занят. Впишите другой или оставьте поле пустым." },
};

export type M7ButtonKind = "primary" | "secondary";
export type M7Button = { label: string; kind: M7ButtonKind; disabled: boolean };
export type M7Answer = { tone: "error"; text: string; rawSummary: string; raw: string };

export type M7VOshibkaInput = {
  company: string;                    // от чьего имени идёт проверка
  limitError: M7ErrorCode;            // ответ на «Остаток»
  fileMb: number | null;              // выбранный файл в мегабайтах; null — файл не выбран
  uploadError: M7ErrorCode | null;    // ответ на «Загрузить планировку»; null — ответа ещё нет
};

export type M7VOshibkaView = {
  title: string;
  lead: string;
  whoLabel: string;
  who: string;
  limit: { title: string; button: M7Button; answer: M7Answer };
  upload: {
    title: string;
    fileLabel: string;
    pick: M7Button;
    fileNote: string | null;          // «Файл выбран · 2,4 МБ»; без файла строки нет
    numberLabel: string;
    numberPlaceholder: string;
    button: M7Button;
    answer: M7Answer | null;
  };
  status: { title: string; note: string; button: M7Button };
  tour: { title: string; button: M7Button; note: string };
  demo: string;
  tip: { text: string; ariaLabel: string };
};

const RAW_SUMMARY = "Показать сырой ответ";

/** 2.4 → «2,4 МБ»: одна цифра после запятой, запятая как в макете; ноль, минус и не число — ошибка, а не «NaN МБ». */
export function formatMb(mb: number): string {
  if (!Number.isFinite(mb) || mb <= 0) throw new RangeError(`размер файла должен быть числом больше 0: ${String(mb)}`);
  return `${mb.toFixed(1).replace(".", ",")} МБ`;
}

/** Ответ-ошибка как в макете: фраза человеку и «сырой ответ» — `HTTP <статус>` и `{ "error": "<код>" }` двумя строками. */
export function errorAnswer(code: M7ErrorCode): M7Answer {
  const e = M7_ERRORS[code];
  if (!e) throw new RangeError(`неизвестный код ошибки: ${String(code)}`);
  return { tone: "error", text: e.text, rawSummary: RAW_SUMMARY, raw: `HTTP ${e.status}\n{ "error": "${code}" }` };
}

export function buildM7VOshibka(input: M7VOshibkaInput): M7VOshibkaView {
  if (!input.company.trim()) throw new RangeError("название компании пустое");
  const hasFile = input.fileMb !== null;
  return {
    title: "Проверка подключения",
    lead: "Только на тест-сайте. Запросы идут через настоящий API.",
    whoLabel: "Проверяем от имени",
    who: input.company,
    limit: { title: "Остаток", button: { label: "Остаток", kind: "secondary", disabled: false }, answer: errorAnswer(input.limitError) },
    upload: {
      title: "Загрузить планировку",
      fileLabel: "Файл",
      pick: { label: "Выбрать файл или фото", kind: "secondary", disabled: false },
      fileNote: hasFile ? `Файл выбран · ${formatMb(input.fileMb as number)}` : null,
      numberLabel: "Номер · необязательно",
      numberPlaceholder: "проверка-<время>",
      // «Загрузить» доступна только с выбранным файлом; в состоянии ошибки она главная (primary) — человеку нужно поправить номер и нажать снова
      button: { label: "Загрузить планировку", kind: "primary", disabled: !hasFile },
      answer: input.uploadError === null ? null : errorAnswer(input.uploadError),
    },
    // статус и тур ждут успешной загрузки: после ошибки недоступны
    status: { title: "Статус", note: "Сначала загрузите планировку.", button: { label: "Статус", kind: "secondary", disabled: true } },
    tour: { title: "Открыть тур", button: { label: "Открыть тур", kind: "secondary", disabled: true }, note: "Станет активной, когда статус — «Готово»." },
    demo: "Макет · данные условные",
    tip: { text: "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).", ariaLabel: "Подсказка" },
  };
}

/** Входные данные состояния из макета: компания «ООО «Ромашка»», остановлена; файл 2,4 МБ; номер занят. */
export const M7_V_OSHIBKA_INPUT: M7VOshibkaInput = {
  company: "ООО «Ромашка»",
  limitError: "company_stopped",
  fileMb: 2.4,
  uploadError: "ref_conflict",
};

/** Ожидаемый вид — ЛИТЕРАЛ из макета (не вычисляется функцией), с ним сверяется результат buildM7VOshibka(M7_V_OSHIBKA_INPUT). */
export const M7_V_OSHIBKA_EXPECTED: M7VOshibkaView = {
  title: "Проверка подключения",
  lead: "Только на тест-сайте. Запросы идут через настоящий API.",
  whoLabel: "Проверяем от имени",
  who: "ООО «Ромашка»",
  limit: {
    title: "Остаток",
    button: { label: "Остаток", kind: "secondary", disabled: false },
    answer: {
      tone: "error",
      text: "Работа с компанией остановлена — новые планировки не принимаются.",
      rawSummary: "Показать сырой ответ",
      raw: 'HTTP 403\n{ "error": "company_stopped" }',
    },
  },
  upload: {
    title: "Загрузить планировку",
    fileLabel: "Файл",
    pick: { label: "Выбрать файл или фото", kind: "secondary", disabled: false },
    fileNote: "Файл выбран · 2,4 МБ",
    numberLabel: "Номер · необязательно",
    numberPlaceholder: "проверка-<время>",
    button: { label: "Загрузить планировку", kind: "primary", disabled: false },
    answer: {
      tone: "error",
      text: "Этот номер уже занят. Впишите другой или оставьте поле пустым.",
      rawSummary: "Показать сырой ответ",
      raw: 'HTTP 409\n{ "error": "ref_conflict" }',
    },
  },
  status: { title: "Статус", note: "Сначала загрузите планировку.", button: { label: "Статус", kind: "secondary", disabled: true } },
  tour: { title: "Открыть тур", button: { label: "Открыть тур", kind: "secondary", disabled: true }, note: "Станет активной, когда статус — «Готово»." },
  demo: "Макет · данные условные",
  tip: { text: "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).", ariaLabel: "Подсказка" },
};
