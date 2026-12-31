// Z3095 (план Астры, задача 160, тип А): данные состояния «Фиды» экрана M4 «Каталог — магазины» (макет vozdukh/m4, состояние fidy).
// Три части: известные ВХОДНЫЕ данные (`FIDY_INPUT`), чистая сборка вида из них (`buildFidyView`) и ОЖИДАЕМЫЙ вид, записанный строками макета (`FIDY_EXPECTED`).
// Состояние воспроизводимо: вид зависит только от входных данных, ни часов, ни случайных чисел, ни сети. Страницу и чужие фикстуры не трогает: это данные для
// тестов (`tests/unit/lk-fixture-m4-fidy.test.ts`) и для будущей реализации состояния (задача типа Б) — она сверяется с этим видом.
// Данные — условные, как в макете («Макет · данные условные»): магазин hoff.ru и числа взяты из макета; людей, почт, ключей и настоящих адресов страниц нет.

/** Итоги фида, которые есть в макете M4: «Карантин» и «Успех». Других подписей макет не знает — выдумывать их здесь нельзя (ошибка загрузки — состояние `oshibka`). */
export type FeedOutcome = "quarantine" | "success";

export type FidyInput = {
  shop: { host: string; quarantine: boolean };
  /** Момент, на который собраны данные (МСК, как в макете): подпись «Данные на 30.12 06:00». */
  freshAt: { day: number; month: number; hour: number; minute: number };
  counts: {
    total: number;
    active: number;
    /** Нет данных о наличии — `null` (плитка «—» с пояснением «нет данных»). */
    inStock: number | null;
    withModel: number;
    modelAccepted: number;
    good: number;
    bad: number;
    notNeeded: number;
  };
  feeds: readonly { name: string; updatedAt: { day: number; month: number; hour: number; minute: number }; outcome: FeedOutcome; accepted: number; was: number }[];
};

export type Tone = "ok" | "wa";

export type FidyView = {
  back: string;
  title: string;
  status: { label: string; tone: Tone };
  /** Пояснение под названием магазина; у магазина без карантина в состоянии «Фиды» пояснения нет. */
  lead: string | null;
  siteButton: string;
  fresh: string;
  tiles: { label: string; value: string; note?: string }[];
  tabs: { label: string; count: string; active: boolean }[];
  hint: { text: string; tip: string; tipLabel: string };
  table: { head: string[]; rows: { name: string; updated: string; outcome: { label: string; tone: Tone }; accepted: string; was: string }[] };
  cards: { title: string; outcome: { label: string; tone: Tone }; meta: string }[];
  /** Фидов нет вовсе: таблица и карточки пусты. Текст пустого состояния макет задаёт отдельным состоянием (`pusto`), здесь его нет. */
  noFeeds: boolean;
  footnote: string;
};

const MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"] as const;
const OUTCOME: Record<FeedOutcome, { label: string; tone: Tone }> = {
  quarantine: { label: "Карантин", tone: "wa" },
  success: { label: "Успех", tone: "ok" },
};

const two = (n: number): string => String(n).padStart(2, "0");
/** Число с пробелом между тысячами, как в макете: 23009 → «23 009». */
export function ruNum(n: number): string {
  return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}
const clock = (t: { hour: number; minute: number }): string => `${two(t.hour)}:${two(t.minute)}`;
/** «28 дек, 06:00» — подпись обновления фида. */
const feedWhen = (t: FidyInput["feeds"][number]["updatedAt"]): string => `${t.day} ${MONTHS[t.month - 1]}, ${clock(t)}`;

/** Вид состояния «Фиды» из входных данных. Входные данные не меняет. */
export function buildFidyView(input: FidyInput): FidyView {
  const { shop, counts: c, feeds } = input;
  const status = shop.quarantine ? OUTCOME.quarantine : OUTCOME.success;
  return {
    back: "‹ Магазины",
    title: shop.host,
    status,
    lead: shop.quarantine ? "фид принят не полностью" : null,
    siteButton: "Сайт ↗",
    fresh: `Данные на ${two(input.freshAt.day)}.${two(input.freshAt.month)} ${clock(input.freshAt)}`,
    tiles: [
      { label: "Товаров", value: ruNum(c.total) },
      { label: "Активных", value: ruNum(c.active) },
      c.inStock === null ? { label: "В наличии", value: "—", note: "нет данных" } : { label: "В наличии", value: ruNum(c.inStock) },
      { label: "Модель есть", value: ruNum(c.withModel), note: `принято ${c.modelAccepted}` },
      { label: "Годен", value: ruNum(c.good) },
      { label: "Не годен", value: ruNum(c.bad) },
      { label: "Не нужна", value: ruNum(c.notNeeded) },
    ],
    tabs: [
      { label: "Товары", count: ruNum(c.total), active: false },
      { label: "Фиды", count: String(feeds.length), active: true },
    ],
    hint: {
      text: "Неполный фид принимаем, пропавшее не удаляем",
      tip: "Берём сразу то, что читается; пропавшие из фида товары из каталога не удаляем",
      tipLabel: "Подсказка",
    },
    table: {
      head: ["Фид", "Обновлён", "Итог", "Принято"],
      rows: feeds.map((f) => ({ name: f.name, updated: feedWhen(f.updatedAt), outcome: OUTCOME[f.outcome], accepted: ruNum(f.accepted), was: `было ${ruNum(f.was)}` })),
    },
    cards: feeds.map((f) => ({ title: f.name, outcome: OUTCOME[f.outcome], meta: `обновлён ${feedWhen(f.updatedAt)} · принято ${ruNum(f.accepted)} (было ${ruNum(f.was)})` })),
    noFeeds: feeds.length === 0,
    footnote: "Макет · данные условные",
  };
}

/** Известные входные данные состояния — цифры и подписи макета vozdukh/m4. */
export const FIDY_INPUT: FidyInput = {
  shop: { host: "hoff.ru", quarantine: true },
  freshAt: { day: 30, month: 12, hour: 6, minute: 0 },
  counts: { total: 23009, active: 16774, inStock: null, withModel: 740, modelAccepted: 12, good: 6205, bad: 9829, notNeeded: 6235 },
  feeds: [
    { name: "Основной фид", updatedAt: { day: 28, month: 12, hour: 6, minute: 0 }, outcome: "quarantine", accepted: 12480, was: 16774 },
    { name: "Дополнительный фид", updatedAt: { day: 30, month: 12, hour: 6, minute: 10 }, outcome: "success", accepted: 6235, was: 6240 },
  ],
};

/** Ожидаемый вид — строки макета, записанные вручную (не вычисленные), чтобы сборка проверялась против них. */
export const FIDY_EXPECTED: FidyView = {
  back: "‹ Магазины",
  title: "hoff.ru",
  status: { label: "Карантин", tone: "wa" },
  lead: "фид принят не полностью",
  siteButton: "Сайт ↗",
  fresh: "Данные на 30.12 06:00",
  tiles: [
    { label: "Товаров", value: "23 009" },
    { label: "Активных", value: "16 774" },
    { label: "В наличии", value: "—", note: "нет данных" },
    { label: "Модель есть", value: "740", note: "принято 12" },
    { label: "Годен", value: "6 205" },
    { label: "Не годен", value: "9 829" },
    { label: "Не нужна", value: "6 235" },
  ],
  tabs: [
    { label: "Товары", count: "23 009", active: false },
    { label: "Фиды", count: "2", active: true },
  ],
  hint: {
    text: "Неполный фид принимаем, пропавшее не удаляем",
    tip: "Берём сразу то, что читается; пропавшие из фида товары из каталога не удаляем",
    tipLabel: "Подсказка",
  },
  table: {
    head: ["Фид", "Обновлён", "Итог", "Принято"],
    rows: [
      { name: "Основной фид", updated: "28 дек, 06:00", outcome: { label: "Карантин", tone: "wa" }, accepted: "12 480", was: "было 16 774" },
      { name: "Дополнительный фид", updated: "30 дек, 06:10", outcome: { label: "Успех", tone: "ok" }, accepted: "6 235", was: "было 6 240" },
    ],
  },
  cards: [
    { title: "Основной фид", outcome: { label: "Карантин", tone: "wa" }, meta: "обновлён 28 дек, 06:00 · принято 12 480 (было 16 774)" },
    { title: "Дополнительный фид", outcome: { label: "Успех", tone: "ok" }, meta: "обновлён 30 дек, 06:10 · принято 6 235 (было 6 240)" },
  ],
  noFeeds: false,
  footnote: "Макет · данные условные",
};
