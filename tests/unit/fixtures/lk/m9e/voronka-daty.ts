// Данные состояния «voronka-daty» страницы «Отчёт», вкладка «Воронка» в кабинете (Z3293, план Астры №259, тип А, M9e).
// Источник слов — макет `vozdukh/m9e`, состояние `voronka-daty` из `maket-vse/sverka-en-dannye/izvlecheno.json`.
// Состояние: период выбран неверно — дата «По» раньше даты «С»; под полями подпись ошибки, итогов и таблицы нет.
// Чистая функция: из известного входа получается один и тот же вид; ни сети, ни часов (даты приходят входом), ни случайных чисел, ни настоящих людей.
// Боковое меню кабинета — не часть этого состояния (оно общее для страниц кабинета), здесь его нет.

/** Слова макета на вкладке «Воронка» при неверных датах (ровно как в макете; страница их пока не использует). */
export const VORONKA_DATY_TEXTS = {
  title: "Отчёт",
  lead: "Списания и путь ссылок покупателей",
  tabActs: "Для акта",
  tabFunnel: "Воронка",
  fromLabel: "С",
  toLabel: "По",
  submit: "Показать",
  error: "Дата «По» раньше даты «С»",
  demoNote: "Макет · данные условные: компания «Лофт-Дом», сотрудники и числа придуманы.",
} as const;

/** Вкладки по порядку; открыта всегда «Воронка». */
export const VORONKA_TABS = [VORONKA_DATY_TEXTS.tabActs, VORONKA_DATY_TEXTS.tabFunnel] as const;
export const VORONKA_TAB_CURRENT = VORONKA_DATY_TEXTS.tabFunnel;

export type VoronkaPeriodInput = {
  /** Начало периода, «ГГГГ-ММ-ДД». */
  from: string;
  /** Конец периода, «ГГГГ-ММ-ДД». */
  to: string;
};

export type VoronkaDatyView = {
  state: "voronka-daty";
  title: string;
  lead: string;
  tabs: { label: string; current: boolean }[];
  /** Два поля по порядку: «С», потом «По»; неверным помечено «По». Даты показаны как «ДД.ММ.ГГГГ». */
  fields: [
    { kind: "from"; label: string; value: string; invalid: boolean },
    { kind: "to"; label: string; value: string; invalid: boolean },
  ];
  /** Кнопка не закрывается из-за ошибки дат: в макете она обычная (вопрос к дизайну — закрывать ли). */
  submit: { label: string; disabled: boolean };
  /** Подпись ошибки под полями; у верного периода её нет (тогда это другое состояние). */
  error: { text: string; field: "to" };
  /** Итогов («Воронка», «По сотрудникам») при неверных датах нет. */
  results: null;
  demoNote: string;
  /** Счётчики для проверки состава экрана. */
  counts: { tabs: number; fields: number; invalidFields: number; errors: number; results: number };
};

/** «ГГГГ-ММ-ДД» → «ДД.ММ.ГГГГ»; несуществующая дата («2026-02-30») и другой вид — ошибка. */
export function formatDay(iso: string, field = "date"): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) throw new Error(`${field}: нужна дата «ГГГГ-ММ-ДД», пришло «${iso}»`);
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const t = new Date(Date.UTC(y, mo - 1, d));
  if (t.getUTCFullYear() !== y || t.getUTCMonth() !== mo - 1 || t.getUTCDate() !== d) throw new Error(`${field}: такого дня нет «${iso}»`);
  return `${m[3]}.${m[2]}.${m[1]}`;
}

/** Подпись ошибки периода: «По» раньше «С» — ошибка; одна и та же дата в обоих полях — нормально (период в один день). */
export function periodError(input: VoronkaPeriodInput): string | null {
  formatDay(input.from, "from");
  formatDay(input.to, "to");
  // «ГГГГ-ММ-ДД» сравнивается как строка: порядок тот же, что у дат
  return input.to < input.from ? VORONKA_DATY_TEXTS.error : null;
}

export function voronkaDatyView(input: VoronkaPeriodInput): VoronkaDatyView {
  const T = VORONKA_DATY_TEXTS;
  const error = periodError(input);
  if (error === null) throw new Error("period: даты верные — это состояние voronka, а не voronka-daty");
  return {
    state: "voronka-daty",
    title: T.title,
    lead: T.lead,
    tabs: VORONKA_TABS.map((label) => ({ label, current: label === VORONKA_TAB_CURRENT })),
    fields: [
      { kind: "from", label: T.fromLabel, value: formatDay(input.from, "from"), invalid: false },
      { kind: "to", label: T.toLabel, value: formatDay(input.to, "to"), invalid: true },
    ],
    submit: { label: T.submit, disabled: false },
    error: { text: error, field: "to" },
    results: null,
    demoNote: T.demoNote,
    counts: { tabs: VORONKA_TABS.length, fields: 2, invalidFields: 1, errors: 1, results: 0 },
  };
}

/** Входные данные состояния «voronka-daty»: «С» 01.12.2026, «По» 30.11.2026 (как в макете). */
export const VORONKA_DATY_INPUT: VoronkaPeriodInput = { from: "2026-12-01", to: "2026-11-30" };

/** Готовый вид состояния «voronka-daty». */
export const voronkaDatyStateView = (): VoronkaDatyView => voronkaDatyView(VORONKA_DATY_INPUT);
