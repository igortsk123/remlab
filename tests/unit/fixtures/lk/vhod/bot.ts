// Данные состояния «Подключите Телеграм-бота» входа в Админ (Z3154, задача плана Астры №856, тип А, состояние bot).
// Это ЧИСТАЯ функция: из известных входных (админ или партнёр, есть ли ссылка на бота, ошибка, закрытый вход) она даёт ожидаемый вид экрана — заголовок,
// подпись, три шага, кнопки и ссылки по порядку, плашку, счётчики. Без базы, сети и времени; секретов и настоящих людей нет (имя бота — из `lib/lk/bot-name`, оно публичное).
// Откуда строки: настоящий экран — `components/lk/LoginForm.tsx` (шаг «bot»; тест проверяет, что каждый текст стоит в файле экрана);
// макет — `maket-vse/sverka-en-dannye/izvlecheno.json`, ключ `vhod`, состояния `bot` и `bot-podskazka` (`MAKET_BOT`); расхождения макета и экрана названы в `RASKHOZHDENIYA`, ничего не скрыто.
// Экран и другие фикстуры не трогает.

import { LK_BOT_LABEL } from "@/lib/lk/bot-name";

/** Тексты экрана «bot» — те же, что в `LoginForm.tsx`. Тест сверяет каждый фрагмент с исходником экрана. */
export const BOT_TEXT = {
  brandAdmin: "RemLab Админ",
  brandPartner: "RemLab ЛК",
  title: "Подключите Телеграм-бота",
  lead: "Один раз — чтобы бот знал, куда присылать коды. Номер в боте должен совпадать с тем, который вы дали нам.",
  step1Head: "Откройте в Телеграме бота",
  step2: "Нажмите «Start» (или «Запустить»).",
  step3: "Нажмите «Поделиться номером».",
  openBot: "Открыть бота в Телеграме",
  submit: "Готово — получить код",
  changePhone: "Изменить номер",
  perm: "Войти постоянным кодом",
  server: "Не получилось. Попробуйте ещё раз.",
  blockedHead: "Слишком много попыток. Вход откроется в",
} as const;

export type VhodBotErrorKind = "server";
export type VhodBotInput = {
  /** Вход в «Админ» (true) или в кабинет партнёра (false): различается только надпись над формой. */
  admin: boolean;
  /** Ссылка на бота; null — её нет (кнопки «Открыть бота» на экране нет). */
  botLink: string | null;
  /** Ошибка после «Готово — получить код»: null — без ошибки. */
  error?: VhodBotErrorKind | null;
  /** Закрытый вход: время открытия «ЧЧ:ММ» (готовая строка — часовой пояс зависит от компьютера); null — вход открыт. */
  blockedAt?: string | null;
};

export type VhodBotButton = { label: string; kind: "link" | "submit" | "text"; disabled: boolean; href: string | null };
export type VhodBotView = {
  brand: string;
  title: string;
  lead: string;
  steps: string[];
  /** Кнопки и ссылки сверху вниз, как на экране: «Открыть бота» (если есть ссылка), «Готово — получить код», «Изменить номер», «Войти постоянным кодом». */
  buttons: VhodBotButton[];
  /** Плашки (role=alert): ошибка и/или «Слишком много попыток…»; пусто — плашек нет. */
  alerts: string[];
  counters: { steps: number; buttons: number; alerts: number; links: number };
};

const BLOCKED_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

/** Ожидаемый вид экрана «bot» по входным. Одни и те же входные дают один и тот же результат; входные не меняются. */
export function vhodBotView(input: VhodBotInput): VhodBotView {
  const { admin, botLink, error = null, blockedAt = null } = input;
  if (botLink !== null && !/^https:\/\/t\.me\/[A-Za-z0-9_]+(\?start=[A-Za-z0-9_]+)?$/.test(botLink)) throw new Error(`vhod-bot: ссылка на бота должна быть вида https://t.me/имя?start=lk, получено «${botLink}»`);
  if (blockedAt !== null && !BLOCKED_RE.test(blockedAt)) throw new Error(`vhod-bot: blockedAt — «ЧЧ:ММ», получено «${blockedAt}»`);
  const blocked = blockedAt !== null;
  const buttons: VhodBotButton[] = [];
  if (botLink !== null) buttons.push({ label: BOT_TEXT.openBot, kind: "link", disabled: false, href: botLink });
  buttons.push({ label: BOT_TEXT.submit, kind: "submit", disabled: blocked, href: null });
  buttons.push({ label: BOT_TEXT.changePhone, kind: "text", disabled: false, href: null });
  buttons.push({ label: BOT_TEXT.perm, kind: "text", disabled: false, href: null });
  const alerts: string[] = [];
  if (error === "server") alerts.push(BOT_TEXT.server);
  if (blocked) alerts.push(`${BOT_TEXT.blockedHead} ${blockedAt}.`);
  return {
    brand: admin ? BOT_TEXT.brandAdmin : BOT_TEXT.brandPartner,
    title: BOT_TEXT.title,
    lead: BOT_TEXT.lead,
    steps: [`${BOT_TEXT.step1Head} ${LK_BOT_LABEL}.`, BOT_TEXT.step2, BOT_TEXT.step3],
    buttons,
    alerts,
    counters: { steps: 3, buttons: buttons.length, alerts: alerts.length, links: buttons.filter((b) => b.kind === "link").length },
  };
}

/** Готовые состояния для тестов и показа: обычное, без ссылки на бота (пусто), ошибка, закрытый вход. Админский вход. */
export const VHOD_BOT_CASES = {
  obychnoe: { admin: true, botLink: "https://t.me/Remlabenter_bot?start=lk" },
  bezSsylki: { admin: true, botLink: null },
  oshibka: { admin: true, botLink: "https://t.me/Remlabenter_bot?start=lk", error: "server" },
  zakryt: { admin: true, botLink: "https://t.me/Remlabenter_bot?start=lk", blockedAt: "14:05" },
} as const satisfies Record<string, VhodBotInput>;

/** Тексты макета состояний `bot` + `bot-podskazka` (izvlecheno.json → vhod.states), как есть, по порядку. */
export const MAKET_BOT: readonly string[] = [
  "RemLab Админ",
  "Подключите бота",
  "Один раз, чтобы получать коды",
  "Откройте в Телеграме бота «RemLab ЛК».",
  "Нажмите «Запустить».",
  "Нажмите «Поделиться номером».",
  "Открыть бота",
  "Готово — получить код",
  "Изменить номер",
  "Войти постоянным кодом",
  "Макет · данные условные",
  "Номер в боте должен совпадать с тем, который вы дали нам.",
  "Подсказка",
];

/** Расхождения макета и настоящего экрана (на 31.12): макет → экран (null — на экране такого нет). Код экрана здесь не менялся; исправлять — отдельной задачей. */
export const RASKHOZHDENIYA: ReadonlyArray<{ maket: string; ekran: string | null }> = [
  { maket: "Подключите бота", ekran: BOT_TEXT.title },
  { maket: "Один раз, чтобы получать коды", ekran: BOT_TEXT.lead },
  { maket: "Откройте в Телеграме бота «RemLab ЛК».", ekran: `${BOT_TEXT.step1Head} ${LK_BOT_LABEL}.` },
  { maket: "Нажмите «Запустить».", ekran: BOT_TEXT.step2 },
  { maket: "Открыть бота", ekran: BOT_TEXT.openBot },
  { maket: "Макет · данные условные", ekran: null },
  { maket: "Номер в боте должен совпадать с тем, который вы дали нам.", ekran: null },
  { maket: "Подсказка", ekran: null },
];
