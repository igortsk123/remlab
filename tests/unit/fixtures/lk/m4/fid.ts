// Z3099 (план Астры, задача 166, тип А): данные состояния «Фид» экрана M4 «Каталог — магазины» (макет vozdukh/m4, состояние fid: страница одного фида магазина).
// Три части: известные ВХОДНЫЕ данные (`FID_INPUT`), чистая сборка вида из них (`buildFidView`) и ОЖИДАЕМЫЙ вид, записанный строками макета (`FID_EXPECTED`).
// Состояние воспроизводимо: вид зависит только от входных данных, ни часов, ни случайных чисел, ни сети. Страницу и чужие фикстуры файл не трогает: это данные для
// теста (`tests/unit/lk-fixture-m4-fid.test.ts`) и для будущей реализации состояния (задача типа Б) — она сверяется с этим видом.
// Данные условные, как в макете («Макет · данные условные»): адрес `магазин.пример/фид` — из макета; людей, почт, ключей и настоящих адресов нет.
// Меню админки (первые строки состояния в izvlecheno.json с признаком menu) — общая оболочка, к состоянию не относится и здесь не описывается.
// Макет знает только итог «Карантин» (жёлтая метка) и, в состоянии «Фиды», «Успех» (зелёная). Фид без карантина здесь получает «Успех» и НЕ получает плашки — текста для неё в макете нет.

export type FidTime = { day: number; month: number; hour: number; minute: number };

export type FidInput = {
  /** Магазин: подпись «‹ hoff.ru» над названием фида. */
  shopHost: string;
  feedName: string;
  /** Фид принят не полностью (карантин) — каталог не тронут, вручную принять нельзя. */
  quarantine: boolean;
  /** Принято в последнем запуске. */
  accepted: number;
  address: string;
  nextRun: FidTime;
  /** Файл фида: сколько предложений в нём и когда он снят. */
  file: { offers: number; at: FidTime };
  lastRun: FidTime;
  /** Последний успешный запуск; «прошлое» для процента карантина — его `accepted`. Без него процент считать нечем, поэтому поле обязательное. */
  lastSuccess: { at: FidTime; accepted: number };
  /** Наличие в фиде: нет данных — `null`. */
  inStock: number | null;
  /** «Товары фида ›» — сколько товаров фида в каталоге. */
  products: number;
  /** Принято по дням, % от прошлого; первый столбец — 1-е число месяца `month`, всего столько столбцов, сколько дней в ряду. */
  daily: { month: number; percents: readonly number[]; quarantineIndex: number | null };
  /** Порог карантина, % от прошлого (пунктир на графике). */
  threshold: number;
};

export type Tone = "ok" | "wa";
export type BarKind = "normal" | "quarantine" | "empty";

export type FidView = {
  back: string;
  title: string;
  status: { label: string; tone: Tone };
  /** Плашка карантина: жирная фраза и пояснение; у фида без карантина её нет. */
  note: { lead: string; rest: string } | null;
  lines: { label: string; value: string; link?: true }[];
  chart: {
    title: string;
    /** Высота столбика в процентах, не меньше 3 (как в макете: пустой день всё равно виден). */
    bars: { height: number; kind: BarKind }[];
    /** Положение пунктира от низа графика, %. */
    threshold: number;
    axis: [string, string, string];
  };
  footnote: string;
};

const MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"] as const;
const two = (n: number): string => String(n).padStart(2, "0");
/** Число с пробелом между тысячами, как в макете: 16774 → «16 774». */
export function ruNum(n: number): string {
  return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}
const clock = (t: { hour: number; minute: number }): string => `${two(t.hour)}:${two(t.minute)}`;
/** «28 дек, 06:00». */
export const whenText = (t: FidTime): string => `${t.day} ${MONTHS[t.month - 1]}, ${clock(t)}`;
/** Процент «принято от прошлого»: до целого, как в макете (12 480 из 16 774 → 74 %). */
export const percentOfPrev = (accepted: number, prev: number): number => Math.round((accepted / prev) * 100);

/** Вид состояния «Фид» из входных данных. Входные данные не меняет. */
export function buildFidView(input: FidInput): FidView {
  const prev = input.lastSuccess.accepted;
  const { percents, month, quarantineIndex } = input.daily;
  return {
    back: `‹ ${input.shopHost}`,
    title: input.feedName,
    status: input.quarantine ? { label: "Карантин", tone: "wa" } : { label: "Успех", tone: "ok" },
    note: input.quarantine
      ? { lead: `Принято ${ruNum(input.accepted)} из ${ruNum(prev)} — ${percentOfPrev(input.accepted, prev)} % от прошлого.`, rest: "Каталог не тронут, принять вручную нельзя." }
      : null,
    lines: [
      { label: "Адрес", value: input.address },
      { label: "Следующий запуск", value: whenText(input.nextRun) },
      { label: "Файл фида", value: `${ruNum(input.file.offers)} предложений · ${whenText(input.file.at)}` },
      { label: "Последний запуск", value: whenText(input.lastRun) },
      { label: "Последний успешный", value: `${whenText(input.lastSuccess.at)} · ${ruNum(prev)}` },
      { label: "Наличие в фиде", value: input.inStock === null ? "нет данных" : ruNum(input.inStock) },
      { label: "Товары фида ›", value: ruNum(input.products), link: true },
    ],
    chart: {
      title: "Принято по дням",
      bars: percents.map((h, i) => ({ height: Math.max(h, 3), kind: i === quarantineIndex ? "quarantine" : h === 0 ? "empty" : "normal" })),
      threshold: input.threshold,
      axis: [`1 ${MONTHS[month - 1]}`, "пунктир — порог карантина", `${percents.length} ${MONTHS[month - 1]}`],
    },
    footnote: "Макет · данные условные",
  };
}

/** Известные входные данные состояния — цифры и подписи макета vozdukh/m4 (BARS, FID). */
export const FID_INPUT: FidInput = {
  shopHost: "hoff.ru",
  feedName: "Основной фид",
  quarantine: true,
  accepted: 12480,
  address: "магазин.пример/фид",
  nextRun: { day: 31, month: 12, hour: 6, minute: 0 },
  file: { offers: 12480, at: { day: 28, month: 12, hour: 5, minute: 58 } },
  lastRun: { day: 28, month: 12, hour: 6, minute: 0 },
  lastSuccess: { at: { day: 27, month: 12, hour: 6, minute: 0 }, accepted: 16774 },
  inStock: null,
  products: 16774,
  // 30 дней декабря; индекс 28 (29-й столбец) макет красит как карантин, а последний (30 дек) — 0, пустой.
  daily: {
    month: 12,
    percents: [92, 90, 93, 95, 94, 96, 97, 95, 94, 96, 98, 97, 96, 95, 97, 99, 98, 97, 96, 98, 100, 99, 98, 97, 98, 99, 100, 99, 74, 0],
    quarantineIndex: 28,
  },
  threshold: 70,
};

/** Ожидаемый вид — строки макета, записанные вручную (не вычисленные), чтобы сборка проверялась против них. */
export const FID_EXPECTED: FidView = {
  back: "‹ hoff.ru",
  title: "Основной фид",
  status: { label: "Карантин", tone: "wa" },
  note: { lead: "Принято 12 480 из 16 774 — 74 % от прошлого.", rest: "Каталог не тронут, принять вручную нельзя." },
  lines: [
    { label: "Адрес", value: "магазин.пример/фид" },
    { label: "Следующий запуск", value: "31 дек, 06:00" },
    { label: "Файл фида", value: "12 480 предложений · 28 дек, 05:58" },
    { label: "Последний запуск", value: "28 дек, 06:00" },
    { label: "Последний успешный", value: "27 дек, 06:00 · 16 774" },
    { label: "Наличие в фиде", value: "нет данных" },
    { label: "Товары фида ›", value: "16 774", link: true },
  ],
  chart: {
    title: "Принято по дням",
    bars: [
      ...[92, 90, 93, 95, 94, 96, 97, 95, 94, 96, 98, 97, 96, 95, 97, 99, 98, 97, 96, 98, 100, 99, 98, 97, 98, 99, 100, 99].map((height) => ({ height, kind: "normal" as const })),
      { height: 74, kind: "quarantine" },
      { height: 3, kind: "empty" },
    ],
    threshold: 70,
    axis: ["1 дек", "пунктир — порог карантина", "30 дек"],
  },
  footnote: "Макет · данные условные",
};
