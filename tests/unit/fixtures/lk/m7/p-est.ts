// Данные состояния «Есть подписка» (p-est) экрана M7 «Подписка» (план Астры №619, тип А). Чистая функция: из входных данных подписки собирает вид экрана
// (шапка, карточка подписки, счета, письма, подсказки). Без обращений к сети, базе, времени и часовому поясу: один и тот же вход всегда даёт один и тот же вид.
// Источник строк — maket-vse/vozdukh/m7 (состояние p-est) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ m7, p-est); всё условное
// («Макет · данные условные»): настоящих людей, ключей, телефонов и ссылок здесь нет, почта — на зарезервированном домене .example.
// Страницу и чужие фикстуры файл не трогает. Деньги и числа пишутся как в макете: группы по три цифры через обычный пробел.

export type M7Tone = "success" | "neutral";

/** Статус подписки (плашка в шапке карточки). В макете p-est один — «Действует» (класс pill ok). */
export type M7SubStatus = "active";
export const M7_SUB_STATUS: Record<M7SubStatus, { label: string; tone: M7Tone }> = {
  active: { label: "Действует", tone: "success" },
};

/** Статус счёта в таблице: «Оплачен» (pill ok) и «Ждём оплату» (pill gr). */
export type M7InvoiceStatus = "paid" | "waiting";
export const M7_INVOICE_STATUS: Record<M7InvoiceStatus, { label: string; tone: M7Tone }> = {
  paid: { label: "Оплачен", tone: "success" },
  waiting: { label: "Ждём оплату", tone: "neutral" },
};

/** Короткие названия месяцев в номере счёта («от 15 дек.»). */
export const M7_MONTH_SHORT = ["янв.", "февр.", "март", "апр.", "мая", "июня", "июля", "авг.", "сент.", "окт.", "нояб.", "дек."] as const;
/** Полные названия месяцев в родительном падеже («15 января 2027»). */
export const M7_MONTH_LONG = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"] as const;

export const M7_TIPS = {
  /** Подсказка у строки «Счёт». */
  billingDay: "Выпало на выходной — счёт в ближайший рабочий день.",
  /** Подсказка у заголовка «Счета подписки». */
  invoices: "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
  /** Подсказка у письма про остаток. */
  mail: "Письмо, когда остатка хватит меньше чем на 10 дней, потом меньше чем на 3 дня и когда он кончился. Считаем по среднему расходу за 14 дней, не чаще раза в сутки.",
} as const;

export type M7Invoice = {
  no: number;                       // номер счёта
  date: string;                     // «ГГГГ-ММ-ДД»
  qty: number;                      // планировок в пакете
  sum: number;                      // сумма, ₽
  advance: number | null;           // зачтённый аванс, ₽; null — аванса нет
  status: M7InvoiceStatus;
};

export type M7PEstInput = {
  id: string;                       // «П-0012»
  status: M7SubStatus;
  perMonth: number;                 // планировок в месяц
  price: number;                    // цена одной, ₽
  billingDay: number;               // число месяца, 1–31
  nextInvoice: string;              // «ГГГГ-ММ-ДД»
  email: string;
  edo: { operator: string; id: string };
  change: { from: string; perMonth: number; billingDay: number } | null;   // изменение с такой-то даты; null — не запланировано
  partnerCode: string;
  invoices: readonly M7Invoice[];   // в порядке макета, не пересортировываются
  mailOn: boolean;                  // отметка «Письма, когда пакет кончается»
};

export type M7Row = { label: string; value: string; tip: string | null };
export type M7Action = { label: string; kind: "secondary" | "danger" };
export type M7InvoiceRow = { number: string; pack: string; advance: string | null; status: { label: string; tone: M7Tone }; action: string };

export type M7PEstView = {
  title: string;
  lead: string;
  card: { heading: string; status: { label: string; tone: M7Tone }; rows: M7Row[]; change: string | null; actions: M7Action[] };
  invoices: { heading: string; tip: string; partnerLabel: string; partnerCode: string; columns: [string, string, string]; rows: M7InvoiceRow[] };
  mail: { label: string; checked: boolean; tip: string };
  demo: string;
};

/** 30000 → «30 000»; не целое и отрицательное — ошибка, а не тихое «NaN». */
export function groupDigits(n: number): string {
  if (!Number.isInteger(n) || n < 0) throw new RangeError(`число должно быть целым от 0: ${String(n)}`);
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

function daysIn(year: number, month: number): number {
  if (month === 2) return year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0) ? 29 : 28;
  return [4, 6, 9, 11].includes(month) ? 30 : 31;
}

/** Разбор «ГГГГ-ММ-ДД» без Date: поясов и «сегодня» нет; несуществующий день (2027-02-29) — ошибка. */
export function parseIso(iso: string): { y: number; m: number; d: number } {
  const x = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const y = x ? Number(x[1]) : 0;
  const m = x ? Number(x[2]) : 0;
  const d = x ? Number(x[3]) : 0;
  if (!x || m < 1 || m > 12 || d < 1 || d > daysIn(y, m)) throw new RangeError(`дата должна быть «ГГГГ-ММ-ДД» и существовать: ${iso}`);
  return { y, m, d };
}

/** «2027-01-15» → «15 января 2027». */
export function longDate(iso: string): string {
  const { y, m, d } = parseIso(iso);
  return `${d} ${M7_MONTH_LONG[m - 1]} ${y}`;
}

/** «2026-12-15» → «15 дек.» (для номера счёта). */
export function shortDate(iso: string): string {
  const { m, d } = parseIso(iso);
  return `${d} ${M7_MONTH_SHORT[m - 1]}`;
}

function dayOfMonth(n: number): number {
  if (!Number.isInteger(n) || n < 1 || n > 31) throw new RangeError(`число месяца должно быть от 1 до 31: ${String(n)}`);
  return n;
}

function positive(n: number, what: string): number {
  if (!Number.isInteger(n) || n < 1) throw new RangeError(`${what} должно быть целым от 1: ${String(n)}`);
  return n;
}

export function buildM7PEst(input: M7PEstInput): M7PEstView {
  if (!input.id.trim()) throw new RangeError("номер подписки пустой");
  if (!input.partnerCode.trim()) throw new RangeError("код партнёра пустой");
  const perMonth = positive(input.perMonth, "пакет в месяц");
  const price = positive(input.price, "цена");
  const total = perMonth * price;
  const st = M7_SUB_STATUS[input.status];
  const ch = input.change;
  return {
    title: "Подписка",
    lead: "Счёт каждый месяц — без повторного оформления.",
    card: {
      heading: `Подписка ${input.id}`,
      status: { ...st },
      rows: [
        { label: "Пакет в месяц", value: `${groupDigits(perMonth)} × ${groupDigits(price)} ₽ = ${groupDigits(total)} ₽`, tip: null },
        { label: "Счёт", value: `${dayOfMonth(input.billingDay)}-го числа`, tip: M7_TIPS.billingDay },
        { label: "Ближайший счёт", value: longDate(input.nextInvoice), tip: null },
        { label: "Почта", value: input.email, tip: null },
        { label: "ЭДО", value: `${input.edo.operator}, ${input.edo.id}`, tip: null },
      ],
      change: ch ? `С ${longDate(ch.from)}: ${groupDigits(positive(ch.perMonth, "пакет после изменения"))} в месяц, ${dayOfMonth(ch.billingDay)}-го числа` : null,
      actions: [
        { label: "Изменить", kind: "secondary" },
        { label: "Отменить подписку", kind: "danger" },
      ],
    },
    invoices: {
      heading: "Счета подписки",
      tip: M7_TIPS.invoices,
      partnerLabel: "Код партнёра",
      partnerCode: input.partnerCode,
      columns: ["Счёт", "Пакет", "Статус"],
      rows: input.invoices.map((i) => ({
        number: `№ ${positive(i.no, "номер счёта")} от ${shortDate(i.date)}`,
        pack: `${groupDigits(positive(i.qty, "размер пакета"))} шт. · ${groupDigits(i.sum)} ₽`,
        advance: i.advance === null ? null : `с авансом ${groupDigits(i.advance)} ₽`,
        status: { ...M7_INVOICE_STATUS[i.status] },
        action: "Скачать PDF",
      })),
    },
    mail: { label: "Письма, когда пакет кончается", checked: input.mailOn, tip: M7_TIPS.mail },
    demo: "Макет · данные условные",
  };
}

/** Входные данные состояния из макета: подписка П-0012, 200 × 150 ₽, счёт 15-го, с 15.02.2027 — 250 в месяц, 10-го. */
export const M7_P_EST_INPUT: M7PEstInput = {
  id: "П-0012",
  status: "active",
  perMonth: 200,
  price: 150,
  billingDay: 15,
  nextInvoice: "2027-01-15",
  email: "anna@romashka.example",
  edo: { operator: "Диадок", id: "2BE-0000" },
  change: { from: "2027-02-15", perMonth: 250, billingDay: 10 },
  partnerCode: "RL-4F7K2",
  invoices: [
    { no: 27, date: "2026-12-15", qty: 200, sum: 30000, advance: null, status: "paid" },
    { no: 26, date: "2026-11-15", qty: 200, sum: 30000, advance: 4000, status: "paid" },
    { no: 28, date: "2027-01-15", qty: 150, sum: 24000, advance: null, status: "waiting" },
  ],
  mailOn: true,
};

/** Ожидаемый вид — ЛИТЕРАЛ из макета (не вычисляется функцией): с ним сверяется результат buildM7PEst(M7_P_EST_INPUT). */
export const M7_P_EST_EXPECTED: M7PEstView = {
  title: "Подписка",
  lead: "Счёт каждый месяц — без повторного оформления.",
  card: {
    heading: "Подписка П-0012",
    status: { label: "Действует", tone: "success" },
    rows: [
      { label: "Пакет в месяц", value: "200 × 150 ₽ = 30 000 ₽", tip: null },
      { label: "Счёт", value: "15-го числа", tip: "Выпало на выходной — счёт в ближайший рабочий день." },
      { label: "Ближайший счёт", value: "15 января 2027", tip: null },
      { label: "Почта", value: "anna@romashka.example", tip: null },
      { label: "ЭДО", value: "Диадок, 2BE-0000", tip: null },
    ],
    change: "С 15 февраля 2027: 250 в месяц, 10-го числа",
    actions: [
      { label: "Изменить", kind: "secondary" },
      { label: "Отменить подписку", kind: "danger" },
    ],
  },
  invoices: {
    heading: "Счета подписки",
    tip: "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
    partnerLabel: "Код партнёра",
    partnerCode: "RL-4F7K2",
    columns: ["Счёт", "Пакет", "Статус"],
    rows: [
      { number: "№ 27 от 15 дек.", pack: "200 шт. · 30 000 ₽", advance: null, status: { label: "Оплачен", tone: "success" }, action: "Скачать PDF" },
      { number: "№ 26 от 15 нояб.", pack: "200 шт. · 30 000 ₽", advance: "с авансом 4 000 ₽", status: { label: "Оплачен", tone: "success" }, action: "Скачать PDF" },
      { number: "№ 28 от 15 янв.", pack: "150 шт. · 24 000 ₽", advance: null, status: { label: "Ждём оплату", tone: "neutral" }, action: "Скачать PDF" },
    ],
  },
  mail: {
    label: "Письма, когда пакет кончается",
    checked: true,
    tip: "Письмо, когда остатка хватит меньше чем на 10 дней, потом меньше чем на 3 дня и когда он кончился. Считаем по среднему расходу за 14 дней, не чаще раза в сутки.",
  },
  demo: "Макет · данные условные",
};
