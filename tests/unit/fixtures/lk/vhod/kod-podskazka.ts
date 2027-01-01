// Z3148 (план Астры № 847, тип А): данные состояния «kod-podskazka» экрана «Вход в Админ» (макет M16/vozdukh/vhod, ключ vhod в izvlecheno.json).
// Состояние: человек на шаге «код из Телеграма», нажал «?» — подсказка раскрыта под шапкой. Чистая функция: входные данные → ожидаемый вид.
// Подписи записаны литералами из макета (15 текстов состояния, у закрытой подсказки — 14). Настоящих людей и номеров нет: телефон условный, как в макете.

export const KOD_TIP = "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.";

export type KodPodskazkaInput = {
  /** Телефон в виде «+7 900 123-45-67» — как его показывает форма. */
  phone: string;
  /** Сколько секунд осталось до повторной отправки кода; 0 — можно отправить снова. */
  secondsLeft: number;
  /** Подсказка «?» раскрыта. */
  tipOpen: boolean;
};

export type KodPodskazkaView = {
  brand: string;
  heading: string;
  lead: string;
  tip: { buttonLabel: string; expanded: boolean; text: string | null };
  openBot: string;
  code: { label: string; placeholder: string; maxLength: number };
  submit: string;
  /** Ожидание — строка-статус без кнопки; готово — кнопка «Отправить код ещё раз». */
  resend: { kind: "wait" | "button"; text: string };
  links: string[];
  demoNote: string;
  /** Сколько текстов на экране (для сверки с макетом: подсказка открыта — 15, закрыта — 14). */
  textCount: number;
};

/** Вход известных значений — состояние из макета. */
export const KOD_PODSKAZKA_INPUT: KodPodskazkaInput = { phone: "+7 900 123-45-67", secondsLeft: 42, tipOpen: true };

const PHONE_RE = /^\+7 \d{3} \d{3}-\d{2}-\d{2}$/;

export function kodPodskazkaView(input: KodPodskazkaInput): KodPodskazkaView {
  if (!PHONE_RE.test(input.phone)) throw new RangeError("phone: ожидается вид «+7 900 123-45-67»");
  if (!Number.isInteger(input.secondsLeft) || input.secondsLeft < 0) throw new RangeError("secondsLeft: целое число секунд, не меньше 0");

  const resend = input.secondsLeft > 0
    ? { kind: "wait" as const, text: `Ещё раз — через ${input.secondsLeft} с` }
    : { kind: "button" as const, text: "Отправить код ещё раз" };
  const links = ["Изменить номер", "Войти постоянным кодом"];
  const tipText = input.tipOpen ? KOD_TIP : null;

  // Тексты по порядку макета: логотип, название, заголовок, подпись, «?» (aria), подсказка (если открыта), бот, поле, плейсхолдер, «Войти», повтор, ссылки, пометка макета.
  const texts = ["R", "RemLab Админ", "Код из Телеграма", "Отправили на", "Подсказка", ...(tipText ? [tipText] : []), "Открыть бота", "Код", "6 цифр", "Войти", resend.text, ...links, "Макет · данные условные"];
  // В макете текст подсказки лежит у кнопки «?» ещё и в атрибуте data-tip — всегда, открыта подсказка или нет (отсюда +1).
  const textCount = texts.length + 1;

  return {
    brand: "RemLab Админ",
    heading: "Код из Телеграма",
    lead: `Отправили на ${input.phone}`,
    tip: { buttonLabel: "Подсказка", expanded: input.tipOpen, text: tipText },
    openBot: "Открыть бота",
    code: { label: "Код", placeholder: "6 цифр", maxLength: 6 },
    submit: "Войти",
    resend,
    links,
    demoNote: "Макет · данные условные",
    textCount,
  };
}
