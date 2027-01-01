// Данные состояния «bot-podskazka» экрана «Вход в Админ» (Z3156, план Астры №859, тип А).
// Источник слов — макет `vozdukh/vhod`, состояния `bot` и `bot-podskazka` из `maket-vse/sverka-en-dannye/izvlecheno.json`.
// Чистая функция: из известного входа получается один и тот же вид; ни сети, ни часов, ни случайных чисел, ни настоящих людей и ключей.

/** Слова макета на шаге «Подключите бота» (ровно как в макете; страница их пока не использует). */
export const BOT_STEP_TEXTS = {
  logo: "R",
  brand: "RemLab Админ",
  heading: "Подключите бота",
  lead: "Один раз, чтобы получать коды",
  demoNote: "Макет · данные условные",
  hint: "Номер в боте должен совпадать с тем, который вы дали нам.",
  hintButtonLabel: "Подсказка",
  openBot: "Открыть бота",
  submit: "Готово — получить код",
  changePhone: "Изменить номер",
  permanentCode: "Войти постоянным кодом",
} as const;

export type BotStepInput = {
  /** Имя бота в тексте первого шага; из настроек экрана, не секрет. */
  botName: string;
  /** Подсказка раскрыта (`bot-podskazka`) или закрыта (`bot`). */
  hintOpen: boolean;
  /** Идёт ли отправка: кнопка «Готово» занята и не нажимается. */
  busy?: boolean;
};

export type BotStepView = {
  state: "bot" | "bot-podskazka";
  step: "bot";
  brand: string;
  heading: string;
  lead: string;
  /** Три шага по порядку, с номером. */
  steps: { n: number; text: string }[];
  buttons: { kind: "secondary" | "primary"; label: string; disabled: boolean }[];
  links: { kind: "change-phone" | "permanent-code"; label: string }[];
  /** Подсказка у значка «?»: текст показан, только когда она раскрыта. */
  hint: { open: boolean; text: string | null; buttonLabel: string };
  demoNote: string;
  /** Все тексты экрана по порядку — ровно как в `izvlecheno.json` (макет `vhod`, состояния `bot` и `bot-podskazka`): значок «R», марка, заголовок, пояснение, шаги, кнопки, ссылки,
   *  метка макета, раскрытая подсказка (только в `bot-podskazka`), текст подсказки у значка «?» (data-tip) и его подпись «Подсказка» (aria-label) — последние два есть всегда. */
  texts: string[];
  /** Счётчики для проверки состава экрана; `texts` — длина списка `texts` (14 у `bot`, 15 у `bot-podskazka`, как в макете). */
  counts: { steps: number; buttons: number; links: number; texts: number };
};

/** Имя бота должно быть непустым и без пробелов по краям: иначе в шаге 1 будет пустая или кривая подпись. */
export function botStepView(input: BotStepInput): BotStepView {
  const name = input.botName.trim();
  if (name === "") throw new Error("botName: нужно имя бота");
  const T = BOT_STEP_TEXTS;
  const steps = [
    { n: 1, text: `Откройте в Телеграме бота «${name}».` },
    { n: 2, text: "Нажмите «Запустить»." },
    { n: 3, text: "Нажмите «Поделиться номером»." },
  ];
  const buttons = [
    { kind: "secondary" as const, label: T.openBot, disabled: false },
    { kind: "primary" as const, label: T.submit, disabled: input.busy === true },
  ];
  const links = [
    { kind: "change-phone" as const, label: T.changePhone },
    { kind: "permanent-code" as const, label: T.permanentCode },
  ];
  const hint = { open: input.hintOpen, text: input.hintOpen ? T.hint : null, buttonLabel: T.hintButtonLabel };
  // Правило счёта одно, как у соседних фикстур «Вход в Админ» и в `izvlecheno.json`: считается каждый текст и каждая подпись, в том числе «R», data-tip и «Подсказка».
  const texts = [
    T.logo,
    T.brand,
    T.heading,
    T.lead,
    ...steps.map((s) => s.text),
    ...buttons.map((b) => b.label),
    ...links.map((l) => l.label),
    T.demoNote,
    ...(input.hintOpen ? [T.hint] : []),
    T.hint,
    T.hintButtonLabel,
  ];
  return {
    state: input.hintOpen ? "bot-podskazka" : "bot",
    step: "bot",
    brand: T.brand,
    heading: T.heading,
    lead: T.lead,
    steps,
    buttons,
    links,
    hint,
    demoNote: T.demoNote,
    texts,
    counts: { steps: steps.length, buttons: buttons.length, links: links.length, texts: texts.length },
  };
}

/** Входные данные состояния «bot-podskazka»: подсказка раскрыта, отправки нет. */
export const BOT_PODSKAZKA_INPUT: BotStepInput = { botName: "RemLab ЛК", hintOpen: true };

/** Готовый вид состояния «bot-podskazka». */
export const botPodskazkaView = (): BotStepView => botStepView(BOT_PODSKAZKA_INPUT);
