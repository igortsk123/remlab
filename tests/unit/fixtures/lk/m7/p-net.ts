// Данные состояния «Нет подписки» экрана M7 «Подписка» (план Астры №613, тип А). Чистая функция: из входных данных компании собирает вид экрана
// (форма «Оформить подписку», кнопка с причиной отказа, блок «Счета подписки», письма). Без обращений к сети, базе, времени и часовому поясу —
// один и тот же вход всегда даёт один и тот же вид.
// Источник строк — maket-vse/vozdukh/m7 (состояние p-net) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ m7, p-net). Данные из макета условные
// («Макет · данные условные»): настоящих людей, ключей, телефонов и ссылок здесь нет; почта — на зарезервированном домене .example.
// Страницу и чужие фикстуры файл не трогает. Меню и шапку (рамка v3.2) он не описывает: это общая оболочка, а не состояние экрана.

/** Подсказка «?» (в макете — `data-tip`) и подпись для экранных читалок (`aria-label`). */
export const M7_TIP_ARIA = "Подсказка";

export const M7_TIPS = {
  subscribe: "Оплачивать не обязательно: пока счёт не оплачен, ничего не меняется. Отменить можно в любой момент.",
  planned: "Чем больше в месяц, тем дешевле каждая.",
  day: "От 1 до 28. Если выпало на выходной — счёт в ближайший рабочий день.",
  email: "Сюда придут счёт и подтверждение.",
  invoices: "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
  mail: "Письмо, когда остатка хватит меньше чем на 10 дней, потом меньше чем на 3 дня и когда он кончился. Считаем по среднему расходу за 14 дней, не чаще раза в сутки.",
} as const;

/** Что написано под выключенной кнопкой. Тексты — из макета: p-net (нет числа) и p-forma (число месяца вне 1–28). */
export const M7_WHY = {
  planned: "Укажите число планировок.",
  day: "Не хватает: число месяца от 1 до 28.",
} as const;

const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"] as const;

export type M7PNetInput = {
  planned: number | null;          // «Планировок в месяц»; null — поле пустое
  day: number;                     // «Число для счёта», 1–28
  firstMonth: string;              // «ГГГГ-ММ» — месяц первого счёта
  email: string;                   // «Почта для счетов»
  edoOperator: string | null;      // «ЭДО · если согласован»; null — не заполнено
  edoId: string | null;            // «Ваш номер у оператора»
  partnerCode: string;             // код партнёра для платёжки
  mailOn: boolean;                 // «Письма, когда пакет кончается»
};

export type M7Field = { label: string; value: string | null; placeholder: string | null; tip: string | null };

export type M7PNetView = {
  title: string;
  lead: string;
  formTitle: string;
  formTip: string;
  tipAria: string;
  fields: M7Field[];
  submit: { label: string; disabled: boolean; why: string | null };
  invoices: { title: string; tip: string; partnerLabel: string; partnerCode: string; empty: string; rows: [] };
  mail: { label: string; tip: string; on: boolean };
  demo: string;
};

/** «2027-01» → «январь 2027»; не «ГГГГ-ММ» — ошибка (без Date: поясов и «сегодня» здесь нет). */
export function monthLabel(ym: string): string {
  const m = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(ym);
  if (!m) throw new RangeError(`месяц должен быть «ГГГГ-ММ»: ${ym}`);
  return `${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

/** Почта для счетов: одна «@», непустое имя и домен с точкой, без пробелов. */
export function isEmail(s: string): boolean {
  return /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(s);
}

const isDay = (n: number) => Number.isInteger(n) && n >= 1 && n <= 28;

export function buildM7PNet(input: M7PNetInput): M7PNetView {
  const p = input.planned;
  if (p !== null && (!Number.isInteger(p) || p < 1)) throw new RangeError(`планировок в месяц — целое от 1 или null: ${String(p)}`);
  if (!Number.isInteger(input.day)) throw new RangeError(`число для счёта должно быть целым: ${String(input.day)}`);
  if (!isEmail(input.email)) throw new RangeError(`почта для счетов не похожа на почту: ${input.email}`);
  if (!input.partnerCode.trim()) throw new RangeError("код партнёра пустой");
  const first = monthLabel(input.firstMonth);
  const why = p === null ? M7_WHY.planned : !isDay(input.day) ? M7_WHY.day : null;
  return {
    title: "Подписка",
    lead: "Счёт каждый месяц — без повторного оформления.",
    formTitle: "Оформить подписку",
    formTip: M7_TIPS.subscribe,
    tipAria: M7_TIP_ARIA,
    fields: [
      { label: "Планировок в месяц", value: p === null ? null : String(p), placeholder: p === null ? "Например, 200" : null, tip: M7_TIPS.planned },
      { label: "Число для счёта", value: String(input.day), placeholder: null, tip: M7_TIPS.day },
      { label: "Первый счёт", value: first, placeholder: null, tip: null },
      { label: "Почта для счетов", value: input.email, placeholder: null, tip: M7_TIPS.email },
      { label: "ЭДО · если согласован", value: input.edoOperator, placeholder: input.edoOperator === null ? "Оператор, например Диадок" : null, tip: null },
      { label: "Ваш номер у оператора", value: input.edoId, placeholder: input.edoId === null ? "ID в ЭДО" : null, tip: null },
    ],
    submit: { label: "Оформить подписку", disabled: why !== null, why },
    invoices: { title: "Счета подписки", tip: M7_TIPS.invoices, partnerLabel: "Код партнёра", partnerCode: input.partnerCode, empty: "Счетов пока нет.", rows: [] },
    mail: { label: "Письма, когда пакет кончается", tip: M7_TIPS.mail, on: input.mailOn },
    demo: "Макет · данные условные",
  };
}

/** Входные данные состояния из макета: число планировок не введено, 15-е число, первый счёт — январь 2027, ЭДО пусто, письма включены. */
export const M7_P_NET_INPUT: M7PNetInput = {
  planned: null,
  day: 15,
  firstMonth: "2027-01",
  email: "anna@romashka.example",
  edoOperator: null,
  edoId: null,
  partnerCode: "RL-4F7K2",
  mailOn: true,
};

/** Ожидаемый вид — дословно из макета (p-net), записан литералом, а не вычислен тем же кодом. */
export const M7_P_NET_EXPECTED: M7PNetView = {
  title: "Подписка",
  lead: "Счёт каждый месяц — без повторного оформления.",
  formTitle: "Оформить подписку",
  formTip: "Оплачивать не обязательно: пока счёт не оплачен, ничего не меняется. Отменить можно в любой момент.",
  tipAria: "Подсказка",
  fields: [
    { label: "Планировок в месяц", value: null, placeholder: "Например, 200", tip: "Чем больше в месяц, тем дешевле каждая." },
    { label: "Число для счёта", value: "15", placeholder: null, tip: "От 1 до 28. Если выпало на выходной — счёт в ближайший рабочий день." },
    { label: "Первый счёт", value: "январь 2027", placeholder: null, tip: null },
    { label: "Почта для счетов", value: "anna@romashka.example", placeholder: null, tip: "Сюда придут счёт и подтверждение." },
    { label: "ЭДО · если согласован", value: null, placeholder: "Оператор, например Диадок", tip: null },
    { label: "Ваш номер у оператора", value: null, placeholder: "ID в ЭДО", tip: null },
  ],
  submit: { label: "Оформить подписку", disabled: true, why: "Укажите число планировок." },
  invoices: {
    title: "Счета подписки",
    tip: "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
    partnerLabel: "Код партнёра",
    partnerCode: "RL-4F7K2",
    empty: "Счетов пока нет.",
    rows: [],
  },
  mail: {
    label: "Письма, когда пакет кончается",
    tip: "Письмо, когда остатка хватит меньше чем на 10 дней, потом меньше чем на 3 дня и когда он кончился. Считаем по среднему расходу за 14 дней, не чаще раза в сутки.",
    on: true,
  },
  demo: "Макет · данные условные",
};
