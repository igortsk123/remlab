// Z3152 · план Астры №853 (тип А, «Вход в Админ», состояние `kod-blok` — «слишком много попыток»): данные состояния для проверок экрана.
// Источники: строки состояния — `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ `vhod`, состояние `kod-blok`) и макет `vozdukh/vhod` (блок BLOK, «5. слишком много попыток:
// плашка со временем, кнопка неактивна»); правило счёта времени — `components/lk/LoginForm.tsx` (`fail`: ответ 429 → `until = now + max(1, retryAfterSec || запасное) с`;
// `blocked = now < until`; плашка `Вход откроется в <ЧЧ:ММ>`). Страницу не трогаем, чужих фикстур нет: файл самостоятельный, секретов и настоящих людей в нём нет.
//
// Что внутри: входные данные (`KOD_BLOK_VKHOD`: условный номер из макета, момент «сейчас», ответ сервера 429, часовой пояс показа) → чистая функция `kodBlokVid`,
// которая собирает ожидаемый вид (подписи, кнопки, плашка, счётчики) без часов и сети: одинаковый вход — одинаковый вид. Расхождения макета и текущего кода (заголовок
// «Код из Телеграма» и «Открыть бота» в макете, «Введите код из Телеграма» и «Открыть бота в Телеграме» в коде) — дело задачи экрана; фикстура описывает макет.

/** Ответ закрытого входа (HTTP 429), как его читает форма: `retryAfterSec` — через сколько секунд откроется, `error: "locked"` — закрыт по числу попыток. */
export type Otvet429 = { retryAfterSec?: number; error?: string };

export type KodBlokInput = {
  /** Номер, как его показывает форма (условный из макета, не настоящий человек). */
  phone: string;
  /** Когда пришёл ответ 429, миллисекунды эпохи (форма считает закрытие от этого момента). */
  otvetV: number;
  /** «Сейчас», миллисекунды эпохи — задаётся явно, часов внутри нет. */
  now: number;
  /** Ответ сервера 429, по которому форма считает, до какого момента закрыто. */
  otvet: Otvet429;
  /** В каком часовом поясе показать время «Вход откроется в …» (форма показывает местное время браузера — для предсказуемости пояс задан). */
  timeZone: string;
};

/** Запасное время закрытия, когда сервер не сказал точно: закрыт по попыткам — 15 минут, иначе 60 секунд (как `LOCK_FALLBACK_SEC` и `60` в `fail`). */
export const ZAPAS_ZAKRYT_SEK = 15 * 60;
export const ZAPAS_POVTOR_SEK = 60;

/** Момент, до которого закрыт вход. `Number(retryAfterSec) || запасное`, не меньше одной секунды — как в форме. */
export function zakrytoDo(now: number, otvet: Otvet429): number {
  const zapas = otvet.error === "locked" ? ZAPAS_ZAKRYT_SEK : ZAPAS_POVTOR_SEK;
  return now + Math.max(1, Number(otvet.retryAfterSec) || zapas) * 1000;
}

/**
 * «ЧЧ:ММ» в заданном поясе, с нулём впереди — по виду то же, что `toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })` в форме.
 * От данных ICU машины зависит только пояс (он задан явно); слова и разделитель локали не берутся: цифры часа и минут — из `en-US`
 * (есть в любой сборке Node, в том числе с урезанным ICU), а «ЧЧ:ММ» собирается здесь. Полночь в `h23` иногда даёт «24» — берём остаток от 24.
 */
export function chasy(ms: number, timeZone: string): string {
  const chasti = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone }).formatToParts(new Date(ms));
  const chislo = (tip: "hour" | "minute"): number => {
    const n = Number(chasti.find((p) => p.type === tip)?.value);
    if (!Number.isInteger(n)) throw new RangeError(`chasy: нет части «${tip}» для пояса ${timeZone}`);
    return n;
  };
  const dvuznachnoe = (n: number): string => String(n).padStart(2, "0");
  return `${dvuznachnoe(chislo("hour") % 24)}:${dvuznachnoe(chislo("minute"))}`;
}

export type KodBlokVid = {
  marka: string;
  zagolovok: string;
  podzagolovok: string;
  /** Подсказка «?» — текст по нажатию. */
  podskazka: string;
  pole: { podpis: string; podskazkaVvoda: string; oshibka: boolean };
  /** Плашка с временем; `null` — вход уже открыт, плашки нет. */
  plashka: { tekst: string; rol: "alert" } | null;
  /** Кнопка «Войти»: пока закрыто — неактивна и помечена `aria-disabled`. */
  vojti: { podpis: string; neaktivna: boolean };
  knopkaBot: string;
  /** Ссылки под кнопкой, по порядку. Пока закрыто, «Отправить код ещё раз» и обратный отсчёт не показываются (макет). */
  ssylki: string[];
  primechanie: string;
  schetchiki: {
    /** Закрыто сейчас? */
    zakryto: boolean;
    /** Сколько секунд до открытия, вверх; 0, когда открыто. */
    sekundDoOtkrytiya: number;
    /** Сколько минут до открытия, вверх; 0, когда открыто. */
    minutDoOtkrytiya: number;
    /** Момент открытия, ISO UTC — для сверки. */
    otkroetsyaISO: string;
  };
};

const TEKST_BLOK = (vremya: string): string => `Слишком много попыток. Вход откроется в ${vremya}.`;

/** Ожидаемый вид экрана «код из Телеграма» при закрытом входе; после времени открытия — тот же экран без плашки и с рабочей кнопкой. */
export function kodBlokVid(inp: KodBlokInput): KodBlokVid {
  const do_ = zakrytoDo(inp.otvetV, inp.otvet);
  const zakryto = inp.now < do_;
  const ostalos = Math.max(0, do_ - inp.now);
  return {
    marka: "RemLab Админ",
    zagolovok: "Код из Телеграма",
    podzagolovok: `Отправили на ${inp.phone}`,
    podskazka: "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.",
    pole: { podpis: "Код", podskazkaVvoda: "6 цифр", oshibka: false },
    plashka: zakryto ? { tekst: TEKST_BLOK(chasy(do_, inp.timeZone)), rol: "alert" } : null,
    vojti: { podpis: "Войти", neaktivna: zakryto },
    knopkaBot: "Открыть бота",
    ssylki: ["Изменить номер", "Войти постоянным кодом"],
    primechanie: "Макет · данные условные",
    schetchiki: {
      zakryto,
      sekundDoOtkrytiya: zakryto ? Math.ceil(ostalos / 1000) : 0,
      minutDoOtkrytiya: zakryto ? Math.ceil(ostalos / 60000) : 0,
      otkroetsyaISO: new Date(do_).toISOString(),
    },
  };
}

/** Входные данные состояния `kod-blok`: 1 января 2027, 11:30:00 UTC; сервер сказал «через 5 минут» → откроется 11:35 UTC = 14:35 по Москве — как в макете. */
export const KOD_BLOK_VKHOD: KodBlokInput = {
  phone: "+7 900 123-45-67",
  otvetV: Date.UTC(2027, 0, 1, 11, 30, 0),
  now: Date.UTC(2027, 0, 1, 11, 30, 0),
  otvet: { retryAfterSec: 300 },
  timeZone: "Europe/Moscow",
};
