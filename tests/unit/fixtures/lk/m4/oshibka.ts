// Данные состояния «Ошибка» экрана M4 «Магазины / Товары / Фиды» (план Астры №178, тип А). Чистая функция: из входных данных магазина собирает вид экрана
// (счётчики, подписи, плашки, блок ошибки). Без обращений к сети, базе, времени и часовому поясу — один и тот же вход всегда даёт один и тот же вид.
// Источник строк — maket-vse/vozdukh/m4 (состояние oshibka) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ m4, oshibka); цифры — из макета, они условные
// («Макет · данные условные»): настоящих людей, ключей, телефонов и ссылок здесь нет. Страницу и чужие фикстуры файл не трогает.
// Числа пишутся как в макете: группы по три цифры через обычный пробел, «нет данных» — длинное тире и пометка.

export type M4Status = "quarantine" | "success" | "stale" | "empty" | "never";
export type M4Tone = "warning" | "success" | "danger" | "neutral";

/** Плашки статуса магазина из списка макета (класс wa / ok / er / gr). */
export const M4_STATUS: Record<M4Status, { label: string; tone: M4Tone }> = {
  quarantine: { label: "Карантин", tone: "warning" },
  success: { label: "Успех", tone: "success" },
  stale: { label: "Давно не обновлялся", tone: "danger" },
  empty: { label: "Пусто", tone: "neutral" },
  never: { label: "Не запускался", tone: "neutral" },
};

/** Подписи блока ошибки по тому, что не загрузилось (в макете — товары). */
export const M4_FAILED: Record<"products", { title: string; hint: string; retry: string }> = {
  products: { title: "Товары не загрузились.", hint: "Отметки сохранены. Не помогло — напишите в чат.", retry: "Повторить" },
};

export type M4OshibkaInput = {
  shop: string;
  statuses: readonly M4Status[];
  lead: string | null;              // фраза под заголовком, например «фид принят не полностью»
  updatedAt: string;                // «ГГГГ-ММ-ДД чч:мм», без часового пояса
  totals: {
    products: number; active: number; inStock: number | null;   // null — наличие неизвестно
    withModel: number; fit: number; unfit: number; notNeeded: number;
  };
  accepted: number;                 // из «Модель есть» — принято
  feeds: number;
  failed: "products";
};

export type M4OshibkaView = {
  back: string;
  title: string;
  statuses: { label: string; tone: M4Tone }[];
  lead: string | null;
  site: string;
  fresh: string;
  stats: { label: string; value: string; note: string | null }[];
  tabs: { label: string; count: string; active: boolean }[];
  table: null;                      // при ошибке списка нет
  filters: null;                    // и фильтров нет
  error: { role: "alert"; title: string; hint: string; retry: string };
  demo: string;
};

const DASH = "—";

/** 23009 → «23 009»; не целое и отрицательное — ошибка, а не тихое «NaN». */
export function groupDigits(n: number): string {
  if (!Number.isInteger(n) || n < 0) throw new RangeError(`счётчик должен быть целым числом от 0: ${String(n)}`);
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

/** «2026-12-30 06:00» → «30.12 06:00» без Date: поясов и «сегодня» здесь нет. */
export function freshStamp(updatedAt: string): string {
  const m = /^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01]) ([01]\d|2[0-3]):([0-5]\d)$/.exec(updatedAt);
  if (!m) throw new RangeError(`updatedAt должен быть «ГГГГ-ММ-ДД чч:мм»: ${updatedAt}`);
  return `Данные на ${m[3]}.${m[2]} ${m[4]}:${m[5]}`;
}

export function buildM4Oshibka(input: M4OshibkaInput): M4OshibkaView {
  if (!input.shop.trim()) throw new RangeError("название магазина пустое");
  const t = input.totals;
  const failed = M4_FAILED[input.failed];
  return {
    back: "‹ Магазины",
    title: input.shop,
    statuses: input.statuses.map((s) => ({ ...M4_STATUS[s] })),
    lead: input.lead,
    site: "Сайт ↗",
    fresh: freshStamp(input.updatedAt),
    stats: [
      { label: "Товаров", value: groupDigits(t.products), note: null },
      { label: "Активных", value: groupDigits(t.active), note: null },
      t.inStock === null
        ? { label: "В наличии", value: DASH, note: "нет данных" }
        : { label: "В наличии", value: groupDigits(t.inStock), note: null },
      { label: "Модель есть", value: groupDigits(t.withModel), note: `принято ${groupDigits(input.accepted)}` },
      { label: "Годен", value: groupDigits(t.fit), note: null },
      { label: "Не годен", value: groupDigits(t.unfit), note: null },
      { label: "Не нужна", value: groupDigits(t.notNeeded), note: null },
    ],
    tabs: [
      { label: "Товары", count: groupDigits(t.products), active: true },
      { label: "Фиды", count: groupDigits(input.feeds), active: false },
    ],
    table: null,
    filters: null,
    error: { role: "alert", title: failed.title, hint: failed.hint, retry: failed.retry },
    demo: "Макет · данные условные",
  };
}

/** Входные данные состояния из макета: магазин «hoff.ru», карантин, наличие неизвестно. */
export const M4_OSHIBKA_INPUT: M4OshibkaInput = {
  shop: "hoff.ru",
  statuses: ["quarantine"],
  lead: "фид принят не полностью",
  updatedAt: "2026-12-30 06:00",
  totals: { products: 23009, active: 16774, inStock: null, withModel: 740, fit: 6205, unfit: 9829, notNeeded: 6235 },
  accepted: 12,
  feeds: 2,
  failed: "products",
};

/** Ожидаемый вид — ЛИТЕРАЛ из макета (не вычисляется функцией), с ним сверяется результат buildM4Oshibka(M4_OSHIBKA_INPUT). */
export const M4_OSHIBKA_EXPECTED: M4OshibkaView = {
  back: "‹ Магазины",
  title: "hoff.ru",
  statuses: [{ label: "Карантин", tone: "warning" }],
  lead: "фид принят не полностью",
  site: "Сайт ↗",
  fresh: "Данные на 30.12 06:00",
  stats: [
    { label: "Товаров", value: "23 009", note: null },
    { label: "Активных", value: "16 774", note: null },
    { label: "В наличии", value: "—", note: "нет данных" },
    { label: "Модель есть", value: "740", note: "принято 12" },
    { label: "Годен", value: "6 205", note: null },
    { label: "Не годен", value: "9 829", note: null },
    { label: "Не нужна", value: "6 235", note: null },
  ],
  tabs: [
    { label: "Товары", count: "23 009", active: true },
    { label: "Фиды", count: "2", active: false },
  ],
  table: null,
  filters: null,
  error: { role: "alert", title: "Товары не загрузились.", hint: "Отметки сохранены. Не помогло — напишите в чат.", retry: "Повторить" },
  demo: "Макет · данные условные",
};
