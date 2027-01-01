// Данные состояния «postoyannyj» экрана «Вход в Админ» (Z3158, план Астры №862, тип А).
// Источник слов — макет `vozdukh/vhod`, состояния `postoyannyj` и `postoyannyj-podskazka` из `maket-vse/sverka-en-dannye/izvlecheno.json`.
// Чистая функция: из известного входа получается один и тот же вид; ни сети, ни часов, ни случайных чисел, ни настоящих людей и ключей.
// Сам код на вид не попадает никогда — только сколько цифр введено: постоянный код — секрет, его нельзя светить в данных и снимках.

/** Слова макета на шаге «Постоянный код» (ровно как в макете; страница их пока не использует). */
export const POSTOYANNYJ_TEXTS = {
  brand: "RemLab Админ",
  heading: "Постоянный код",
  lead: "Телефон и код из 6 цифр",
  phoneLabel: "Телефон",
  phonePlaceholder: "+7 900 123-45-67",
  codeLabel: "Постоянный код",
  codePlaceholder: "6 цифр",
  submit: "Войти",
  getTelegramCode: "Получить код в Телеграме",
  noAccess: "Нет доступа? Попросите подключить ваш телефон.",
  demoNote: "Макет · данные условные",
  hint: "Постоянный код из 6 цифр вам выдали. Бот не нужен.",
  hintButtonLabel: "Подсказка",
  /** Подпись ошибки номера — та же, что в форме входа (состояние `forma-oshibka` макета). */
  phoneError: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
} as const;

/** Длина постоянного кода. */
export const POSTOYANNYJ_CODE_LENGTH = 6;

export type PostoyannyjInput = {
  /** Что набрано в поле «Телефон» (как набрали; пустое — поле пустое). */
  phone: string;
  /** Что набрано в поле кода. Только чтобы посчитать цифры; в вид не попадает. */
  code: string;
  /** Подсказка раскрыта (`postoyannyj-podskazka`) или закрыта (`postoyannyj`). */
  hintOpen: boolean;
  /** Идёт ли отправка: кнопка «Войти» занята и не нажимается. */
  busy?: boolean;
};

export type PostoyannyjView = {
  state: "postoyannyj" | "postoyannyj-podskazka";
  step: "postoyannyj";
  brand: string;
  heading: string;
  lead: string;
  /** Два поля по порядку: телефон, потом код. */
  fields: [
    { kind: "phone"; label: string; placeholder: string; value: string; empty: boolean; error: string | null },
    { kind: "code"; label: string; placeholder: string; digits: number; empty: boolean; complete: boolean; masked: true },
  ];
  submit: { label: string; disabled: boolean };
  link: { kind: "telegram-code"; label: string };
  noAccess: string;
  /** Подсказка у значка «?»: текст показан, только когда она раскрыта. */
  hint: { open: boolean; text: string | null; buttonLabel: string };
  demoNote: string;
  /** Можно ли отправлять: номер подходит, код из 6 цифр и отправка не идёт. */
  ready: boolean;
  /** Счётчики для проверки состава экрана. */
  counts: { fields: number; buttons: number; links: number; errors: number; texts: number };
};

/** Номер в виде макета: +7 900 123-45-67. */
export const PHONE_PATTERN = /^\+7 \d{3} \d{3}-\d{2}-\d{2}$/;

/** Цифры кода — только числа; любые другие знаки код не считает цифрами. */
export function codeDigits(code: string): number {
  return (code.match(/\d/g) ?? []).length;
}

/** Пустое поле — не ошибка (человек ещё не начал); непустой и не по виду — ошибка с подписью макета. */
export function postoyannyjView(input: PostoyannyjInput): PostoyannyjView {
  const T = POSTOYANNYJ_TEXTS;
  const phone = input.phone.trim();
  const phoneEmpty = phone === "";
  const phoneOk = PHONE_PATTERN.test(phone);
  const phoneError = !phoneEmpty && !phoneOk ? T.phoneError : null;
  const digits = codeDigits(input.code);
  const codeComplete = digits === POSTOYANNYJ_CODE_LENGTH && /^\d+$/.test(input.code);
  const busy = input.busy === true;
  const errors = phoneError === null ? 0 : 1;
  // Тексты на экране: марка, заголовок, пояснение, две подписи, кнопка, ссылка, «нет доступа», метка макета,
  // плюс подсказка (если раскрыта) и подпись ошибки (если есть). Подсказка «Подсказка» у значка — не текст экрана.
  const texts = 2 + 1 + 2 + 1 + 1 + 1 + 1 + (input.hintOpen ? 1 : 0) + errors;
  return {
    state: input.hintOpen ? "postoyannyj-podskazka" : "postoyannyj",
    step: "postoyannyj",
    brand: T.brand,
    heading: T.heading,
    lead: T.lead,
    fields: [
      { kind: "phone", label: T.phoneLabel, placeholder: T.phonePlaceholder, value: phone, empty: phoneEmpty, error: phoneError },
      { kind: "code", label: T.codeLabel, placeholder: T.codePlaceholder, digits, empty: digits === 0, complete: codeComplete, masked: true },
    ],
    submit: { label: T.submit, disabled: busy },
    link: { kind: "telegram-code", label: T.getTelegramCode },
    noAccess: T.noAccess,
    hint: { open: input.hintOpen, text: input.hintOpen ? T.hint : null, buttonLabel: T.hintButtonLabel },
    demoNote: T.demoNote,
    ready: phoneOk && codeComplete && !busy,
    counts: { fields: 2, buttons: 1, links: 1, errors, texts },
  };
}

/** Входные данные состояния «postoyannyj»: оба поля пустые, подсказка закрыта, отправки нет (как в макете). */
export const POSTOYANNYJ_INPUT: PostoyannyjInput = { phone: "", code: "", hintOpen: false };

/** Готовый вид состояния «postoyannyj». */
export const postoyannyjStateView = (): PostoyannyjView => postoyannyjView(POSTOYANNYJ_INPUT);
