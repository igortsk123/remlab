// Z3150 (план Астры №850, тип А, экран «Вход в Админ», состояние kod-oshibka — «код из Телеграма введён неверно»).
// Данные состояния для тестов: входные данные → ожидаемый вид экрана. Чистая функция, ни базы, ни сети, ни часов; ничего не читает с диска.
// Строки — из макета `maket-vse/vozdukh/vhod` (KOD_ERR, CODE, MSG, LNK, TIPK) и `sverka-en-dannye/izvlecheno.json` (ключ vhod, состояние kod-oshibka).
// Телефон — условный номер из макета (+7 900 123-…), настоящих людей и кодов нет; введённый код не хранится (поле на экране пустое, подсвечено красным).

export type VhodKodOshibkaInput = {
  screen: "vhod";
  state: "kod-oshibka";
  /** Условный номер из макета: +7 900 123-XX-XX. */
  phone: string;
  /** Что ввели в поле «Код»: на экране поле пустое и подсвечено, сам код мы не храним — поэтому здесь всегда null. */
  enteredCode: null;
  /** Таймер «Ещё раз — через N с» есть только в состоянии kod; здесь вместо него ссылка «Отправить код ещё раз». */
  secondsToResend: null;
  /** Плашка «Вход откроется в ЧЧ:ММ» есть только в состоянии kod-blok. */
  blockedUntil: null;
};

export type Button = { label: string; primary: boolean; enabled: boolean };
export type Field = { label: string; placeholder: string; invalid: boolean };

export type VhodKodOshibkaView = {
  screen: "vhod";
  state: "kod-oshibka";
  brand: { mark: string; name: string };
  heading: string;
  lead: { text: string; phone: string };
  tip: { label: string; text: string };
  buttons: Button[];
  fields: Field[];
  message: { text: string; role: "alert" };
  links: string[];
  /** Счётчики состояния: одно поле (с ошибкой), два доступных действия-кнопки, три ссылки, одно сообщение. */
  counters: { fields: number; invalidFields: number; buttons: number; enabledButtons: number; disabledButtons: number; links: number; messages: number };
  empty: false;
  error: true;
  note: string;
};

const PHONE_RE = /^\+7 900 123-\d{2}-\d{2}$/;

export const VHOD_KOD_OSHIBKA_INPUT: VhodKodOshibkaInput = {
  screen: "vhod",
  state: "kod-oshibka",
  phone: "+7 900 123-45-67",
  enteredCode: null,
  secondsToResend: null,
  blockedUntil: null,
};

const btn = (label: string, primary: boolean, enabled: boolean): Button => ({ label, primary, enabled });

/** Собрать вид состояния из входных данных. Вход не из этого состояния (есть таймер, плашка блокировки, сохранённый код; другой экран/состояние; номер не условный) — ошибка, а не молчаливая подмена. */
export function buildVhodKodOshibka(input: VhodKodOshibkaInput): VhodKodOshibkaView {
  if (input.screen !== "vhod" || input.state !== "kod-oshibka") throw new Error(`фикстура vhod/kod-oshibka получила ${input.screen}/${input.state}`);
  const filled = (["enteredCode", "secondsToResend", "blockedUntil"] as const).filter((k) => input[k] !== null);
  if (filled.length > 0) throw new Error(`состояние kod-oshibka: ${filled.join(", ")} должны быть null (иначе это kod или kod-blok)`);
  if (typeof input.phone !== "string" || !PHONE_RE.test(input.phone)) throw new Error("состояние kod-oshibka: телефон должен быть условным номером вида +7 900 123-XX-XX");
  const buttons = [btn("Открыть бота", false, true), btn("Войти", true, true)];
  const fields: Field[] = [{ label: "Код", placeholder: "6 цифр", invalid: true }];
  const links = ["Отправить код ещё раз", "Изменить номер", "Войти постоянным кодом"];
  return {
    screen: "vhod",
    state: "kod-oshibka",
    brand: { mark: "R", name: "RemLab Админ" },
    heading: "Код из Телеграма",
    lead: { text: "Отправили на", phone: input.phone },
    tip: { label: "Подсказка", text: "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код." },
    buttons,
    fields,
    message: { text: "Неверный код. Проверьте код из бота или введите постоянный.", role: "alert" },
    links,
    counters: {
      fields: fields.length,
      invalidFields: fields.filter((f) => f.invalid).length,
      buttons: buttons.length,
      enabledButtons: buttons.filter((b) => b.enabled).length,
      disabledButtons: buttons.filter((b) => !b.enabled).length,
      links: links.length,
      messages: 1,
    },
    empty: false,
    error: true,
    note: "Макет · данные условные",
  };
}

/** Ожидаемый вид — отдельным литералом (не вызовом функции): тест сверяет функцию с ним. */
export const VHOD_KOD_OSHIBKA_EXPECTED: VhodKodOshibkaView = {
  screen: "vhod",
  state: "kod-oshibka",
  brand: { mark: "R", name: "RemLab Админ" },
  heading: "Код из Телеграма",
  lead: { text: "Отправили на", phone: "+7 900 123-45-67" },
  tip: { label: "Подсказка", text: "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код." },
  buttons: [
    { label: "Открыть бота", primary: false, enabled: true },
    { label: "Войти", primary: true, enabled: true },
  ],
  fields: [{ label: "Код", placeholder: "6 цифр", invalid: true }],
  message: { text: "Неверный код. Проверьте код из бота или введите постоянный.", role: "alert" },
  links: ["Отправить код ещё раз", "Изменить номер", "Войти постоянным кодом"],
  counters: { fields: 1, invalidFields: 1, buttons: 2, enabledButtons: 2, disabledButtons: 0, links: 3, messages: 1 },
  empty: false,
  error: true,
  note: "Макет · данные условные",
};
