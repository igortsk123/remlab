// Данные состояния «forma-zagruzka» страницы «Вход в Админ» (план Астры №832, Z3138): телефон введён и запрос на код ушёл — кнопка занята («Отправляем…», неактивна), ждём ответ.
// Источник — макет `maket-vse/vozdukh/vhod/maket.html` (блок `FORMA_ZAGR`, шапка `HEAD`, поле `PHONE`, подсказка `TIP`) и строки из `maket-vse/sverka-en-dannye/izvlecheno.json`
// (ключ vhod, состояние forma-zagruzka); «Макет · данные условные»: телефон — условный пример макета «+7 900 123-xx-xx», настоящих людей, кодов, токенов и ключей здесь нет.
// Страницу не трогаем: это чистая функция «входные данные → ожидаемый вид», на неё опираются будущие проверки экрана (e2e, сравнение кадров).
//
// Предсказуемость: вид выводится только из входных данных. «forma-zagruzka» — телефон годится И запрос идёт. Запрос не идёт — это обычная форма («forma»); номер не подходит —
// это «forma-oshibka» (подпись «Проверьте номер…»): в обоих случаях функция бросает ошибку, а не рисует «Отправляем…».

export type FormaZagruzkaVhod = {
  /** Телефон, как набран в поле. */
  telefon: string;
  /** Запрос на код отправлен и ответа ещё нет. */
  zapros_idet: boolean;
};

/** Вход состояния из макета: условный телефон из примера, запрос идёт. */
export const FORMA_ZAGRUZKA_VHOD: FormaZagruzkaVhod = { telefon: "+7 900 123-45-67", zapros_idet: true };

export type FormaZagruzkaVid = {
  sostoyanie: "forma-zagruzka";
  brand: { znak: string; nazvanie: string };
  zagolovok: string;
  podpis: string;
  /** Подсказка «?» у заголовка — на экране не видна, открывается по нажатию. */
  podskazka: string;
  pole: { podpis: string; znachenie: string; primer: string; tip: "tel"; oshibka: boolean };
  /** Кнопка входа: пока ждём ответ — занята и неактивна, надпись другая. */
  knopka: { podpis: string; zanyata: boolean; otklyuchena: boolean; vmesto: string };
  ssylki: string[];
  net_dostupa: string;
  /** Видимый текст ПОДРЯД, как его извлекает сверка макета (`izvlecheno.json`): значение поля и подсказка «?» извлечение не берёт; без «Макет · данные условные». */
  tekst: string[];
};

/** Номер в виде из подсказки макета «+7 900 123-45-67». */
const FORMAT = /^\+7 \d{3} \d{3}-\d{2}-\d{2}$/;
/** Условные номера макета: «+7 900 123-xx-xx». Любой другой — возможный настоящий человек. */
const USLOVNYJ = /^\+7 900 123-\d{2}-\d{2}$/;

/** Ожидаемый вид страницы «Вход в Админ», пока запрос на код в пути. Бросает `RangeError`, если это не «forma-zagruzka». */
export function formaZagruzka(vhod: FormaZagruzkaVhod = FORMA_ZAGRUZKA_VHOD): FormaZagruzkaVid {
  if (!FORMAT.test(vhod.telefon)) throw new RangeError(`Номер «${vhod.telefon}» не вида +7 900 123-45-67 — это «forma-oshibka» или пустая форма, а не «Отправляем…»`);
  if (!USLOVNYJ.test(vhod.telefon)) throw new RangeError(`Номер «${vhod.telefon}» не из условного диапазона +7 900 123-xx-xx — в данных не должно быть настоящих номеров`);
  if (!vhod.zapros_idet) throw new RangeError("Запрос не идёт — это обычная форма («forma»), а не «Отправляем…»");
  const brand = { znak: "R", nazvanie: "RemLab Админ" };
  const zagolovok = "Вход в «Админ»";
  const podpis = "Пришлём код в Телеграм";
  const podskazka = "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.";
  const pole = { podpis: "Телефон", znachenie: vhod.telefon, primer: "+7 900 123-45-67", tip: "tel" as const, oshibka: false };
  const knopka = { podpis: "Отправляем…", zanyata: true, otklyuchena: true, vmesto: "Получить код в Телеграме" };
  const ssylki = ["Войти постоянным кодом", "Вход для партнёров"];
  const net_dostupa = "Нет доступа? Попросите подключить ваш телефон.";
  const tekst = [brand.nazvanie, zagolovok, podpis, pole.podpis, knopka.podpis, ...ssylki, net_dostupa];
  return { sostoyanie: "forma-zagruzka", brand, zagolovok, podpis, podskazka, pole, knopka, ssylki: [...ssylki], net_dostupa, tekst };
}
