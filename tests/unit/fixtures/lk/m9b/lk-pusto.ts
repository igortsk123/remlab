// Данные состояния «lk-pusto» экрана «Подключение сайта» (M9b, кабинет компании) — Z3273, план Астры №184, тип А.
// Источник слов — макет `vozdukh/m9b`, состояние `lk-pusto` из `maket-vse/sverka-en-dannye/izvlecheno.json`.
// Чистая функция: из известного входа получается один и тот же вид; ни сети, ни часов, ни случайных чисел, ни настоящих людей.
// Название компании и имя человека в макете условные («данные условные») — здесь они входные данные, не константы экрана.

/** Слова макета (ровно как в макете; страница их пока не использует). */
export const M9B_PUSTO_TEXTS = {
  logo: "RemLab Кабинет",
  heading: "Подключение сайта",
  lead: "Где открывается окно с квартирой.",
  emptyTitle: "Сайтов пока нет",
  emptyText: "Окно пока нигде не откроется. Пришлите адрес сайта в чат.",
  emptyAction: "Написать в чат",
  demoNote: "Макет · данные условные",
  menuButtonLabel: "Меню",
  logout: "Выйти",
} as const;

/** Боковое меню кабинета: группы и пункты по порядку макета; текущий пункт — «Подключение сайта». */
export const M9B_MENU = [
  { group: "Работа", items: ["Задания", "Подключение сайта", "Компания"] },
  {
    group: "Деньги",
    items: ["Лимит", "История", "Отчёт", "Возврат остатка", "Отчёт для акта", "Месячный акт", "Подписка", "Доход по ссылкам"],
  },
  { group: "Справка", items: ["Инструкция для программиста"] },
] as const;

export const M9B_CURRENT_ITEM = "Подключение сайта";

export type LkPustoInput = {
  /** Название компании в боковой панели (в макете условное). */
  company: string;
  /** Имя человека в панели входа (в макете условное). */
  person: string;
  /** Подпись роли: «администратор». */
  role: string;
  /** Сколько сайтов уже подключено: для пустого состояния строго 0. */
  sitesCount: number;
};

export type LkPustoView = {
  state: "lk-pusto";
  screen: "m9b";
  logo: string;
  menu: { group: string; items: { label: string; current: boolean }[] }[];
  company: string;
  account: { text: string; logout: string };
  heading: string;
  lead: string;
  /** Пустое место вместо списка сайтов: заголовок, пояснение и одно действие. */
  empty: { title: string; text: string; action: { label: string; kind: "primary" } };
  demoNote: string;
  menuButtonLabel: string;
  /** Счётчики для проверки состава экрана. */
  counts: { groups: number; items: number; current: number; sites: number; actions: number };
};

const need = (name: string, value: string): string => {
  const v = value.trim();
  if (v === "") throw new Error(`${name}: не может быть пустым`);
  return v;
};

/** Пустое состояние: сайтов нет (`sitesCount` равен нулю); иначе это не «lk-pusto» и вид не собирается. */
export function lkPustoView(input: LkPustoInput): LkPustoView {
  if (!Number.isInteger(input.sitesCount) || input.sitesCount < 0) throw new Error("sitesCount: нужно целое число от нуля");
  if (input.sitesCount !== 0) throw new Error("lk-pusto: сайты есть — это состояние lk-spisok, не lk-pusto");
  const company = need("company", input.company);
  const person = need("person", input.person);
  const role = need("role", input.role);
  const T = M9B_PUSTO_TEXTS;
  const menu = M9B_MENU.map((g) => ({
    group: g.group,
    items: g.items.map((label) => ({ label, current: label === M9B_CURRENT_ITEM })),
  }));
  const items = menu.reduce((n, g) => n + g.items.length, 0);
  const current = menu.reduce((n, g) => n + g.items.filter((i) => i.current).length, 0);
  return {
    state: "lk-pusto",
    screen: "m9b",
    logo: T.logo,
    menu,
    company,
    account: { text: `${person} · ${role}`, logout: T.logout },
    heading: T.heading,
    lead: T.lead,
    empty: { title: T.emptyTitle, text: T.emptyText, action: { label: T.emptyAction, kind: "primary" } },
    demoNote: T.demoNote,
    menuButtonLabel: T.menuButtonLabel,
    counts: { groups: menu.length, items, current, sites: 0, actions: 1 },
  };
}

/** Входные данные состояния «lk-pusto» (условные, как в макете). */
export const LK_PUSTO_INPUT: LkPustoInput = {
  company: "ООО «Мебель-Юг» (условно)",
  person: "Анна К.",
  role: "администратор",
  sitesCount: 0,
};

/** Готовый вид состояния «lk-pusto». */
export const lkPustoDefaultView = (): LkPustoView => lkPustoView(LK_PUSTO_INPUT);
