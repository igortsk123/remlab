// Данные состояния «kod» страницы «Вход в Админ» (план Астры №844, Z3146): код отправлен в Телеграм, поле «Код» пустое, до повторной отправки ещё ждать («Ещё раз — через 42 с»).
// Источник — макет `maket-vse/vozdukh/vhod/maket.html` (блок `KOD`, шапка `HEAD`, поле `CODE`, подсказка `TIPK`) и строки из `maket-vse/sverka-en-dannye/izvlecheno.json`
// (ключ vhod, состояние kod); «Макет · данные условные»: телефон — условный пример макета «+7 900 123-xx-xx», настоящих людей, кодов, токенов и ключей здесь нет.
// Страницу не трогаем: это чистая функция «входные данные → ожидаемый вид», на неё опираются будущие проверки экрана (e2e, сравнение кадров).
//
// Предсказуемость: вид выводится только из входных данных. «kod» — код ещё не введён, не отвергнут, вход не заблокирован и таймер повтора идёт (больше 0). Неверный код — «kod-oshibka»,
// слишком много попыток — «kod-blok», таймер вышел (появляется ссылка «Отправить код ещё раз») — другое состояние; набранный код — такого состояния в макете нет.
// Во всех этих случаях функция бросает ошибку, а не рисует «kod».

export type KodVhod = {
  /** Телефон, на который ушёл код. */
  telefon: string;
  /** Сколько секунд до повторной отправки кода. */
  sekund_do_povtora: number;
  /** Что набрано в поле «Код». */
  vvedeno: string;
  /** Последний введённый код оказался неверным. */
  kod_neverny: boolean;
  /** Слишком много попыток: вход закрыт до срока. */
  vhod_zablokirovan: boolean;
};

/** Вход состояния из макета: условный телефон, ждать 42 с, поле пустое, ошибок и блокировки нет. */
export const KOD_VHOD: KodVhod = { telefon: "+7 900 123-45-67", sekund_do_povtora: 42, vvedeno: "", kod_neverny: false, vhod_zablokirovan: false };

export type KodVid = {
  sostoyanie: "kod";
  brand: { znak: string; nazvanie: string };
  zagolovok: string;
  podpis: { tekst: string; telefon: string };
  /** Подсказка «?» у заголовка — на экране не видна, открывается по нажатию. */
  podskazka: string;
  bot: { podpis: string };
  pole: { podpis: string; znachenie: string; primer: string; maks_znakov: number; klaviatura: "numeric"; oshibka: boolean };
  voyti: { podpis: string; aktivna: boolean };
  povtor: { tekst: string; rol: "status" };
  ssylki: string[];
  /** Видимый текст ПОДРЯД, как его извлекает сверка макета (`izvlecheno.json`): телефон в подписи, образец «6 цифр» в поле и подсказка «?» извлечение берёт отдельно или не берёт; без «Макет · данные условные». */
  tekst: string[];
};

const FORMAT = /^\+7 \d{3} \d{3}-\d{2}-\d{2}$/;
/** Условные номера макета: «+7 900 123-xx-xx». Любой другой — возможный настоящий человек. */
const USLOVNYJ = /^\+7 900 123-\d{2}-\d{2}$/;

/** Ожидаемый вид страницы «Вход в Админ» на шаге «Код из Телеграма». Бросает `RangeError`, если это не «kod». */
export function kod(vhod: KodVhod = KOD_VHOD): KodVid {
  if (!FORMAT.test(vhod.telefon)) throw new RangeError(`Номер «${vhod.telefon}» не вида +7 900 123-45-67`);
  if (!USLOVNYJ.test(vhod.telefon)) throw new RangeError(`Номер «${vhod.telefon}» не из условного диапазона +7 900 123-xx-xx — в данных не должно быть настоящих номеров`);
  if (vhod.vhod_zablokirovan) throw new RangeError("Вход заблокирован — это «kod-blok» (слишком много попыток), а не «kod»");
  if (vhod.kod_neverny) throw new RangeError("Код неверный — это «kod-oshibka», а не «kod»");
  if (vhod.vvedeno !== "") throw new RangeError("В поле «Код» уже что-то набрано — такого состояния в макете нет");
  if (!Number.isInteger(vhod.sekund_do_povtora) || vhod.sekund_do_povtora < 1) throw new RangeError(`До повтора ${vhod.sekund_do_povtora} с — таймер вышел или сломан: появилась бы ссылка «Отправить код ещё раз», это не «kod»`);
  const brand = { znak: "R", nazvanie: "RemLab Админ" };
  const zagolovok = "Код из Телеграма";
  const podpis = { tekst: "Отправили на", telefon: vhod.telefon };
  const podskazka = "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.";
  const bot = { podpis: "Открыть бота" };
  const pole = { podpis: "Код", znachenie: vhod.vvedeno, primer: "6 цифр", maks_znakov: 6, klaviatura: "numeric" as const, oshibka: false };
  const voyti = { podpis: "Войти", aktivna: true };
  const povtor = { tekst: `Ещё раз — через ${vhod.sekund_do_povtora} с`, rol: "status" as const };
  const ssylki = ["Изменить номер", "Войти постоянным кодом"];
  const tekst = [brand.nazvanie, zagolovok, podpis.tekst, bot.podpis, pole.podpis, voyti.podpis, povtor.tekst, ...ssylki];
  return { sostoyanie: "kod", brand, zagolovok, podpis, podskazka, bot, pole, voyti, povtor, ssylki: [...ssylki], tekst };
}
