// Данные состояния «Форма: номер не подходит» экрана «Вход в Админ» (план Астры №841, тип А). Чистая функция: из того, что человек ввёл в поле «Телефон»,
// собирает вид экрана (шапка, поле с признаком ошибки, строка ошибки, кнопка, ссылки). Без сети, базы, времени и часового пояса — один вход даёт один вид.
// Источник строк — maket-vse/vozdukh/vhod (состояние forma-oshibka) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ vhod, forma-oshibka).
// Правило «годен ли номер» не копируется, а берётся из боевого `lib/lk/phone.ts` (тот же, что в `components/lk/LoginForm.tsx`): фикстура не разойдётся с кодом.
// Пустое поле («Введите номер телефона.») в макете не нарисовано — текст взят из `LoginForm.tsx` (TEXT.emptyPhone), помечено ниже.
// Данные условные («Макет · данные условные»): настоящих телефонов здесь нет, только образец «+7 900 123-45-67». Страницу и чужие фикстуры файл не трогает.
import { formatPhone, normalizePhone } from "@/lib/lk/phone";

export const VHOD_TEXT = {
  badPhone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  emptyPhone: "Введите номер телефона.", // LoginForm.tsx, в макете этого состояния нет
} as const;

export type VhodFormaInput = {
  /** Что человек ввёл в поле «Телефон», как есть (до проверки). */
  phoneText: string;
};

export type VhodFormaView = {
  brand: { mark: string; name: string };
  title: string;
  lead: string;
  tip: { text: string; ariaLabel: string; expanded: boolean };
  phone: { label: string; type: "tel"; placeholder: string; value: string; invalid: boolean };
  /** Строка ошибки под полем (role="alert"); null — номер годен, ошибки нет. */
  error: { role: "alert"; text: string } | null;
  submit: { label: string; disabled: boolean };
  links: string[];
  noAccess: string;
  demo: string;
};

/** Что не так с номером: текст из экрана или null, если номер годен. Правило — боевое (`normalizePhone`). */
export function phoneProblem(phoneText: string): string | null {
  if (phoneText.trim() === "") return VHOD_TEXT.emptyPhone;
  return normalizePhone(phoneText) ? null : VHOD_TEXT.badPhone;
}

export function buildVhodForma(input: VhodFormaInput): VhodFormaView {
  const problem = phoneProblem(input.phoneText);
  const norm = normalizePhone(input.phoneText);
  return {
    brand: { mark: "R", name: "RemLab Админ" },
    title: "Вход в «Админ»",
    lead: "Пришлём код в Телеграм",
    tip: { text: "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.", ariaLabel: "Подсказка", expanded: false },
    phone: {
      label: "Телефон",
      type: "tel",
      placeholder: "+7 900 123-45-67",
      value: norm ? formatPhone(norm) : input.phoneText, // годный номер экран приводит к одному виду, негодный оставляет как ввели
      invalid: problem !== null,
    },
    error: problem === null ? null : { role: "alert", text: problem },
    submit: { label: "Получить код в Телеграме", disabled: false }, // кнопка всегда активна: пустое поле — подсказка у поля
    links: ["Войти постоянным кодом", "Вход для партнёров"],
    noAccess: "Нет доступа? Попросите подключить ваш телефон.",
    demo: "Макет · данные условные",
  };
}

/** Входные данные состояния из макета: человек ввёл «+7 900 123-4» — номер оборван. */
export const VHOD_FORMA_OSHIBKA_INPUT: VhodFormaInput = { phoneText: "+7 900 123-4" };

/** Ожидаемый вид — дословно из макета (forma-oshibka), записан литералом, а не вычислен тем же кодом. */
export const VHOD_FORMA_OSHIBKA_EXPECTED: VhodFormaView = {
  brand: { mark: "R", name: "RemLab Админ" },
  title: "Вход в «Админ»",
  lead: "Пришлём код в Телеграм",
  tip: { text: "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.", ariaLabel: "Подсказка", expanded: false },
  phone: { label: "Телефон", type: "tel", placeholder: "+7 900 123-45-67", value: "+7 900 123-4", invalid: true },
  error: { role: "alert", text: "Проверьте номер: он должен быть вида +7 900 123-45-67." },
  submit: { label: "Получить код в Телеграме", disabled: false },
  links: ["Войти постоянным кодом", "Вход для партнёров"],
  noAccess: "Нет доступа? Попросите подключить ваш телефон.",
  demo: "Макет · данные условные",
};
