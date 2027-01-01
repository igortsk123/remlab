// Данные состояния «Вход постоянным кодом, подсказка открыта» входа в Админ (Z3160, задача плана Астры №865, тип А, состояние postoyannyj-podskazka).
// ЧИСТАЯ функция: из известных входных (админ или партнёр, бот отключён, есть ли почта для «Написать нам», ошибка, закрытый вход) она даёт ожидаемый вид экрана —
// надпись, заголовок, подпись, плашку «бот не подключён», два поля, кнопки и ссылки по порядку, нижнюю строку, плашки ошибок, счётчики. Без базы, сети и времени;
// секретов и настоящих людей нет (почта в примерах — example.com).
// Откуда строки: настоящий экран — `components/lk/LoginForm.tsx` (шаг «perm»; тест проверяет, что каждый текст стоит в файле экрана);
// макет — `maket-vse/sverka-en-dannye/izvlecheno.json`, ключ `vhod`, состояние `postoyannyj-podskazka` (`MAKET_POSTOYANNYJ_PODSKAZKA`). Расхождения названы в `RASKHOZHDENIYA`.
// У макета подсказка — всплывашка у значка «?»; на экране значка нет, тот же смысл несёт подпись под заголовком (`hint` = её последнее предложение). Экран и чужие фикстуры не тронуты.

export const PODSKAZKA_TEXT = {
  brandAdmin: "RemLab Админ",
  brandPartner: "RemLab ЛК",
  title: "Вход постоянным кодом",
  lead: "Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.",
  notice: "Код из Телеграма пока не подключён — войдите постоянным кодом.",
  phoneLabel: "Телефон",
  phonePlaceholder: "+7 900 123-45-67",
  codeLabel: "Постоянный код",
  codePlaceholder: "6 цифр",
  submit: "Войти",
  viaTelegram: "Получить код в Телеграме",
  noAccessHead: "Нет доступа?",
  noAccessNoContact: "Попросите, чтобы вам подключили телефон.",
  noAccessContact: "Написать нам",
  emptyPhone: "Введите номер телефона.",
  badPhone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  emptyCode: "Введите 6 цифр кода.",
  badCode: "Код — это 6 цифр.",
  wrong: "Неверный телефон или код. Проверьте и попробуйте ещё раз.",
  server: "Не получилось. Попробуйте ещё раз.",
  blockedHead: "Слишком много попыток. Вход откроется в",
} as const;

export type PodskazkaError = "emptyPhone" | "badPhone" | "emptyCode" | "badCode" | "wrong" | "server";
export type PodskazkaInput = {
  admin: boolean;
  /** Бот отключён (сервер ответил «бота нет»): сверху плашка-пояснение, ссылки «Получить код в Телеграме» нет. */
  botOff?: boolean;
  /** Почта для «Написать нам»; null — её нет (у входа в Админ всегда null): вместо ссылки просьба подключить телефон. */
  contact?: string | null;
  error?: PodskazkaError | null;
  /** Закрытый вход: «ЧЧ:ММ» (готовая строка — часовой пояс зависит от компьютера); null — вход открыт. */
  blockedAt?: string | null;
};

export type PodskazkaField = { label: string; type: "tel" | "password"; placeholder: string; maxLength: number | null; invalid: boolean };
export type PodskazkaButton = { label: string; kind: "submit" | "text"; disabled: boolean };
export type PodskazkaView = {
  brand: string;
  title: string;
  lead: string;
  /** Подсказка макета (значок «?») — на экране это последнее предложение подписи. */
  hint: string;
  /** Плашка «Код из Телеграма пока не подключён…» (role=status); null — её нет. */
  notice: string | null;
  fields: PodskazkaField[];
  /** Кнопка «Войти» и ссылка «Получить код в Телеграме» (её нет при отключённом боте) — сверху вниз. */
  buttons: PodskazkaButton[];
  /** Нижняя строка: «Нет доступа? Попросите…» или «Нет доступа? Написать нам» (с адресом mailto). */
  footer: { text: string; mailto: string | null };
  /** Плашки role=alert: ошибка и/или «Слишком много попыток…». */
  alerts: string[];
  counters: { fields: number; buttons: number; alerts: number; invalidFields: number; links: number };
};

const BLOCKED_RE = /^([01]\d|2[0-3]):[0-5]\d$/;
const MAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Ожидаемый вид по входным. Один вход — один результат; входные не меняются. */
export function podskazkaView(input: PodskazkaInput): PodskazkaView {
  const { admin, botOff = false, contact = null, error = null, blockedAt = null } = input;
  if (contact !== null && !MAIL_RE.test(contact)) throw new Error(`vhod-postoyannyj: почта для «Написать нам» должна быть вида имя@домен, получено «${contact}»`);
  if (blockedAt !== null && !BLOCKED_RE.test(blockedAt)) throw new Error(`vhod-postoyannyj: blockedAt — «ЧЧ:ММ», получено «${blockedAt}»`);
  const blocked = blockedAt !== null;
  const invalid = error !== null;
  const fields: PodskazkaField[] = [
    { label: PODSKAZKA_TEXT.phoneLabel, type: "tel", placeholder: PODSKAZKA_TEXT.phonePlaceholder, maxLength: null, invalid },
    { label: PODSKAZKA_TEXT.codeLabel, type: "password", placeholder: PODSKAZKA_TEXT.codePlaceholder, maxLength: 6, invalid },
  ];
  const buttons: PodskazkaButton[] = [{ label: PODSKAZKA_TEXT.submit, kind: "submit", disabled: blocked }];
  if (!botOff) buttons.push({ label: PODSKAZKA_TEXT.viaTelegram, kind: "text", disabled: false });
  const alerts: string[] = [];
  if (error !== null) alerts.push(PODSKAZKA_TEXT[error]);
  if (blocked) alerts.push(`${PODSKAZKA_TEXT.blockedHead} ${blockedAt}.`);
  const footer =
    contact !== null
      ? { text: `${PODSKAZKA_TEXT.noAccessHead} ${PODSKAZKA_TEXT.noAccessContact}`, mailto: `mailto:${contact}?subject=${encodeURIComponent("Доступ к кабинету RemLab")}` }
      : { text: `${PODSKAZKA_TEXT.noAccessHead} ${PODSKAZKA_TEXT.noAccessNoContact}`, mailto: null };
  return {
    brand: admin ? PODSKAZKA_TEXT.brandAdmin : PODSKAZKA_TEXT.brandPartner,
    title: PODSKAZKA_TEXT.title,
    lead: PODSKAZKA_TEXT.lead,
    hint: "Бот не нужен.",
    notice: botOff ? PODSKAZKA_TEXT.notice : null,
    fields,
    buttons,
    footer,
    alerts,
    counters: { fields: fields.length, buttons: buttons.length, alerts: alerts.length, invalidFields: fields.filter((f) => f.invalid).length, links: contact !== null ? 1 : 0 },
  };
}

/** Готовые состояния (вход в Админ): обычное, бот отключён, неверный код, пустой код (ошибка поля), закрытый вход, с почтой «Написать нам». */
export const PODSKAZKA_CASES = {
  obychnoe: { admin: true },
  botOtkljuchen: { admin: true, botOff: true },
  nevernyj: { admin: true, error: "wrong" },
  pustojKod: { admin: true, error: "emptyCode" },
  zakryt: { admin: true, blockedAt: "14:05" },
  sPochtoj: { admin: false, contact: "pomosh@example.com" },
} as const satisfies Record<string, PodskazkaInput>;

/** Тексты макета состояния `postoyannyj-podskazka` (izvlecheno.json → vhod.states), как есть, по порядку; без значка «R». */
export const MAKET_POSTOYANNYJ_PODSKAZKA: readonly string[] = [
  "RemLab Админ",
  "Постоянный код",
  "Телефон и код из 6 цифр",
  "Телефон",
  "Постоянный код",
  "Войти",
  "Получить код в Телеграме",
  "Нет доступа? Попросите подключить ваш телефон.",
  "Макет · данные условные",
  "Постоянный код из 6 цифр вам выдали. Бот не нужен.",
  "Подсказка",
  "6 цифр",
];

/** Заголовок h1 макета: строка «Постоянный код» совпадает с подписью поля на экране, а заголовок экрана другой («Вход постоянным кодом») — это расхождение, которое список по строкам не видит. */
export const ZAGOLOVOK_MAKETA = "Постоянный код";

/** Расхождения макета и экрана (на 31.12): макет → экран (null — на экране такого нет). Код экрана не менялся; исправлять — отдельной задачей. */
export const RASKHOZHDENIYA: ReadonlyArray<{ maket: string; ekran: string | null }> = [
  { maket: "Телефон и код из 6 цифр", ekran: PODSKAZKA_TEXT.lead },
  { maket: "Нет доступа? Попросите подключить ваш телефон.", ekran: `${PODSKAZKA_TEXT.noAccessHead} ${PODSKAZKA_TEXT.noAccessNoContact}` },
  { maket: "Макет · данные условные", ekran: null },
  { maket: "Постоянный код из 6 цифр вам выдали. Бот не нужен.", ekran: null },
  { maket: "Подсказка", ekran: null },
];
