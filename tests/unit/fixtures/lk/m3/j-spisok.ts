// Данные состояния «j-spisok» экрана M3 «Журнал просмотров» (Админ): список записей, страница 1 из 18 — Z3311, план Астры №496, тип А.
// Источник слов — макет `vozdukh/m3`, состояние `j-spisok` из `maket-vse/sverka-en-dannye/izvlecheno.json`.
// Чистая функция: из известного входа получается один и тот же вид; ни сети, ни часов, ни случайных чисел.
// Люди, номера загрузок, партнёры и числа в макете условные («данные условные») — здесь они входные данные, не константы экрана.

/** Слова макета (ровно как в макете; страница их пока не использует). */
export const M3_JOURNAL_TEXTS = {
  heading: "Журнал просмотров",
  lead: "Кто и когда смотрел ссылки.",
  filterPlaceholder: "Загрузка или партнёр",
  headers: ["Когда ↓", "Кто", "Что сделал", "Загрузка", "Партнёр"],
  prev: "Назад",
  next: "Вперёд",
  demoNote: "Макет · данные условные",
} as const;

export type JournalRow = {
  /** Когда: готовая подпись («30 дек, 15:02»). */
  at: string;
  who: string;
  what: string;
  /** Номер загрузки или «Весь список». */
  upload: string;
  /** Партнёр; null — у записи партнёра нет. */
  partner: string | null;
};

export type JournalInput = {
  /** Всего записей в журнале (для пустого журнала есть отдельное состояние, здесь не меньше одной). */
  total: number;
  page: number;
  pageSize: number;
  /** Что выбрано в списке «Действие»: «все». */
  actionName: string;
  /** Записи этой страницы (в макете показана часть страницы, не больше, чем помещается на ней). */
  rows: JournalRow[];
};

export type JournalView = {
  state: "j-spisok";
  screen: "m3";
  heading: string;
  lead: string;
  filter: { placeholder: string; actionLabel: string };
  counter: string;
  table: { headers: string[]; rows: (JournalRow & { partnerLabel: string })[] };
  pager: { prev: { label: string; disabled: boolean }; position: string; next: { label: string; disabled: boolean } };
  demoNote: string;
  counts: { pages: number; from: number; to: number; rows: number; columns: number };
};

const need = (name: string, value: string): string => {
  const v = value.trim();
  if (v === "") throw new Error(`${name}: не может быть пустым`);
  return v;
};
const whole = (name: string, n: number, min: number): number => {
  if (!Number.isInteger(n) || n < min) throw new Error(`${name}: нужно целое число не меньше ${min}`);
  return n;
};

/** Сколько страниц: записи делятся по `pageSize`, неполная последняя — тоже страница. */
export const pagesOf = (total: number, pageSize: number): number => Math.ceil(total / pageSize);

/** Подпись ячейки «Партнёр»: нет партнёра — прочерк. */
export const PARTNER_NONE = "—";

/** Журнал просмотров, страница со списком. */
export function journalListView(input: JournalInput): JournalView {
  const total = whole("total", input.total, 1);
  const pageSize = whole("pageSize", input.pageSize, 1);
  const pages = pagesOf(total, pageSize);
  const page = whole("page", input.page, 1);
  if (page > pages) throw new Error(`page: страниц всего ${pages}`);
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, total);
  const onPage = to - from + 1;
  if (input.rows.length < 1 || input.rows.length > onPage) throw new Error(`rows: на этой странице от 1 до ${onPage} записей`);
  const action = need("actionName", input.actionName);
  const T = M3_JOURNAL_TEXTS;
  const rows = input.rows.map((r) => ({
    at: need("at", r.at),
    who: need("who", r.who),
    what: need("what", r.what),
    upload: need("upload", r.upload),
    partner: r.partner === null ? null : need("partner", r.partner),
    partnerLabel: r.partner === null ? PARTNER_NONE : r.partner.trim(),
  }));
  return {
    state: "j-spisok",
    screen: "m3",
    heading: T.heading,
    lead: T.lead,
    filter: { placeholder: T.filterPlaceholder, actionLabel: `Действие: ${action}` },
    counter: `${from}–${to} из ${total}`,
    table: { headers: [...T.headers], rows },
    pager: {
      prev: { label: T.prev, disabled: page === 1 },
      position: `${page} из ${pages}`,
      next: { label: T.next, disabled: page === pages },
    },
    demoNote: T.demoNote,
    counts: { pages, from, to, rows: rows.length, columns: T.headers.length },
  };
}

/** Входные данные состояния «j-spisok» (условные, как в макете): 342 записи по 20, первая страница, в макете показаны пять строк. */
export const J_SPISOK_INPUT: JournalInput = {
  total: 342,
  page: 1,
  pageSize: 20,
  actionName: "все",
  rows: [
    { at: "30 дек, 15:02", who: "Владелец", what: "Показал ссылку менеджера", upload: "7F3K-2Q", partner: "Этажи" },
    { at: "30 дек, 15:01", who: "Владелец", what: "Скопировал ссылку покупателя", upload: "7F3K-2Q", partner: "Этажи" },
    { at: "30 дек, 15:00", who: "Владелец", what: "Открыл карточку", upload: "7F3K-2Q", partner: "Этажи" },
    { at: "30 дек, 11:47", who: "Админ · Ольга", what: "Выгрузил список в Excel", upload: "Весь список", partner: null },
    { at: "29 дек, 18:20", who: "Владелец", what: "Открыл ссылку покупателя", upload: "9MDX-4T", partner: "Пробная страница сайта" },
  ],
};

/** Готовый вид состояния «j-spisok». */
export const jSpisokDefaultView = (): JournalView => journalListView(J_SPISOK_INPUT);
