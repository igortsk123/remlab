// Z3140 (план Астры, задача 835, тип А): данные состояния «Форма: телефон» экрана «Вход в Админ» (макет vhod, состояние forma и его соседи по форме).
// Чистая функция: из известных входных данных (что введено в поле телефона, нажата ли кнопка) получается вид экрана — поле, сообщение об ошибке, кнопка.
//   не нажимали            → «forma»          (макет: пустое поле, кнопка «Получить код в Телеграме»);
//   нажали, номер неверный → «forma-oshibka»  («Проверьте номер: он должен быть вида +7 900 123-45-67.», поле с ошибкой);
//   нажали, номер верный   → «forma-zagruzka» (кнопка «Отправляем…» серая, ждём ответа).
// Без секретов и настоящих людей: номер «+7 900 123-45-67» — образец из самого макета («Макет · данные условные»).
// Источник строк: maket-vse/sverka-en-dannye/izvlecheno.json (vhod → forma, forma-oshibka, forma-zagruzka) и vozdukh/vhod/maket.html (PHONE, FORMA, FORMA_ERR, TIP).
// Страницу и чужие фикстуры не трогает; ничего не импортирует — годится и для теста, и для будущей заливки в экран (задачи Б/В).

export interface VhodVkhodForma {
  /** Что введено в поле «Телефон», как есть (пробелы, дефисы и скобки допустимы). */
  telefon: string;
  /** Кнопку «Получить код в Телеграме» уже нажали. */
  nazhali: boolean;
}

export type VhodEtap = "forma" | "forma-oshibka" | "forma-zagruzka";

export interface VhodForma {
  etap: VhodEtap;
  brend: { znachok: string; nazvanie: string };
  zagolovok: string;
  podzagolovok: string;
  pole: { podpis: string; znachenie: string; placeholder: string; tip: "tel"; oshibka: boolean; ariaInvalid: boolean; soobshchenie: string };
  knopka: { podpis: string; aktivna: boolean };
  /** Номер, который уйдёт на сервер (+79001234567); пока не отправляем — `null`. */
  otpravitNomer: string | null;
  ssylki: { podpis: string }[];
  bezDostupa: string;
  primechanie: string;
  podskazka: { tekst: string; ariaLabel: string };
}

/** Входные данные состояния в макете vhod: телефон не введён, кнопку не нажимали. */
export const VKHOD_FORMA: VhodVkhodForma = Object.freeze({ telefon: "", nazhali: false });

/** Номер без пробелов, дефисов и скобок. */
export function tolkoCifry(telefon: string): string {
  return telefon.replace(/[\s\-()]/g, "");
}

/** Российский номер вида +7 и 10 цифр (пробелы, дефисы, скобки не мешают): «+7 900 123-45-67» — верный, «+7 900 123-4» — нет. */
export function nomerVernyj(telefon: string): boolean {
  return /^\+7\d{10}$/.test(tolkoCifry(telefon));
}

export const SOOBSHCHENIE_NOMER = "Проверьте номер: он должен быть вида +7 900 123-45-67.";

/** Вид состояния по входным данным. Чистая: тот же вход → тот же результат, вход не меняется. */
export function sostoyanieForma(vkhod: VhodVkhodForma = VKHOD_FORMA): VhodForma {
  const vernyj = nomerVernyj(vkhod.telefon);
  const etap: VhodEtap = !vkhod.nazhali ? "forma" : vernyj ? "forma-zagruzka" : "forma-oshibka";
  const oshibka = etap === "forma-oshibka";
  return {
    etap,
    brend: { znachok: "R", nazvanie: "RemLab Админ" },
    zagolovok: "Вход в «Админ»",
    podzagolovok: "Пришлём код в Телеграм",
    pole: {
      podpis: "Телефон",
      znachenie: vkhod.telefon,
      placeholder: "+7 900 123-45-67",
      tip: "tel",
      oshibka,
      ariaInvalid: oshibka,
      soobshchenie: oshibka ? SOOBSHCHENIE_NOMER : "",
    },
    knopka: etap === "forma-zagruzka" ? { podpis: "Отправляем…", aktivna: false } : { podpis: "Получить код в Телеграме", aktivna: true },
    otpravitNomer: etap === "forma-zagruzka" ? tolkoCifry(vkhod.telefon) : null,
    ssylki: [{ podpis: "Войти постоянным кодом" }, { podpis: "Вход для партнёров" }],
    bezDostupa: "Нет доступа? Попросите подключить ваш телефон.",
    primechanie: "Макет · данные условные",
    podskazka: { tekst: "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.", ariaLabel: "Подсказка" },
  };
}

/**
 * Все надписи состояния в том порядке, как их выдаёт izvlecheno.json для vhod/forma (и forma-oshibka, forma-zagruzka):
 * сперва видимый текст сверху вниз (с сообщением об ошибке после подписи поля), затем атрибуты (подсказка «?» и aria-label).
 */
export function vseStroki(s: VhodForma): string[] {
  return [
    s.brend.znachok,
    s.brend.nazvanie,
    s.zagolovok,
    s.podzagolovok,
    s.pole.podpis,
    ...(s.pole.soobshchenie ? [s.pole.soobshchenie] : []),
    s.knopka.podpis,
    ...s.ssylki.map((x) => x.podpis),
    s.bezDostupa,
    s.primechanie,
    s.podskazka.tekst,
    s.podskazka.ariaLabel,
  ];
}
