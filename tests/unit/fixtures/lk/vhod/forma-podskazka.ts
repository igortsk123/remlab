// Данные состояния «Вход в Админ» · forma-podskazka (Z3142, задача плана Астры №838, тип А): форма входа администратора, у поля «Телефон» нажали «?» — открыта подсказка.
// Что видно по макету vozdukh/vhod (данные — maket-vse/sverka-en-dannye/izvlecheno.json, ключ vhod, состояние forma-podskazka, 13 надписей):
// значок «R» и «RemLab Админ», заголовок «Вход в «Админ»», строка «Пришлём код в Телеграм», поле «Телефон» со значком «?» (у него открыта подсказка),
// основная кнопка «Получить код в Телеграме», ссылки «Войти постоянным кодом» и «Вход для партнёров», «Нет доступа? …», пометка «Макет · данные условные».
// Чистая функция: из известных входных (открыта ли подсказка) считает вид. Ничего не пишет, в сеть и в базу не ходит, телефонов и настоящих людей здесь нет.
// Тексты записаны по макету — форма входа (`components/lk/LoginForm.tsx`) обязана с ними совпасть (задача Б №839).

export const SCREEN_ID = "vhod";
export const STATE_ID = "forma-podskazka";

/** Тексты по макету (RU). Менять только вместе с макетом. */
export const MAKET = {
  logo: "R",
  brand: "RemLab Админ",
  title: "Вход в «Админ»",
  lead: "Пришлём код в Телеграм",
  phoneLabel: "Телефон",
  submit: "Получить код в Телеграме",
  permLink: "Войти постоянным кодом",
  partnerLink: "Вход для партнёров",
  noAccess: "Нет доступа? Попросите подключить ваш телефон.",
  demoNote: "Макет · данные условные",
  hint: "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.",
  hintLabel: "Подсказка",
} as const;

export type FixtureInput = {
  /** Нажали «?» у поля «Телефон»: подсказка открыта. */
  hintOpen: boolean;
};

/** Известные входные: подсказка открыта — это и есть состояние forma-podskazka. */
export const KNOWN_INPUT: FixtureInput = { hintOpen: true };

export type FixtureView = {
  state: "forma" | "forma-podskazka";
  brand: string;
  title: string;
  lead: string;
  field: { label: string; value: string };
  /** Значок «?»: по наведению показывает тот же текст (`tooltip`), для чтения с экрана подписан «Подсказка». */
  hintButton: { ariaLabel: string; tooltip: string; expanded: boolean };
  /** Всплывающий блок с подсказкой под полем; закрыта — его нет. */
  hintPopup: { text: string } | null;
  primary: { label: string; kind: "primary" };
  links: { label: string }[];
  noAccess: string;
  demoNote: string;
  /** Все надписи экрана по порядку сверху вниз — как их извлекли из макета (13 при открытой подсказке, 12 при закрытой). */
  texts: string[];
};

export function buildView(input: FixtureInput): FixtureView {
  const popup = input.hintOpen ? { text: MAKET.hint } : null;
  const view: Omit<FixtureView, "texts"> = {
    state: input.hintOpen ? "forma-podskazka" : "forma",
    brand: MAKET.brand,
    title: MAKET.title,
    lead: MAKET.lead,
    field: { label: MAKET.phoneLabel, value: "" },
    hintButton: { ariaLabel: MAKET.hintLabel, tooltip: MAKET.hint, expanded: input.hintOpen },
    hintPopup: popup,
    primary: { label: MAKET.submit, kind: "primary" },
    links: [{ label: MAKET.permLink }, { label: MAKET.partnerLink }],
    noAccess: MAKET.noAccess,
    demoNote: MAKET.demoNote,
  };
  // порядок как в макете: после пометки идут подсказка (если открыта), затем «?» с его текстом и подписью
  const texts = [
    MAKET.logo, view.brand, view.title, view.lead, view.field.label, view.primary.label, ...view.links.map((l) => l.label), view.noAccess, view.demoNote,
    ...(popup ? [popup.text] : []), view.hintButton.tooltip, view.hintButton.ariaLabel,
  ];
  return { ...view, texts };
}
