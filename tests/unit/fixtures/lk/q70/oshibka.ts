// Данные состояния «oshibka» экрана q70 «Проверка мешей» (Z3117, план Астры № 370, тип А).
// Экран: заголовок и подсказка остаются, вместо сводки, партии, фильтров и карточек — одна рамка с ролью «alert»: что случилось,
// что с отметками владельца, что делать, и кнопка «Обновить». Строки — из `maket-vse/sverka-en-dannye/izvlecheno.json` (q70 / oshibka) и макета `vozdukh/q70`.
// Только данные и чистые функции: ни страницы, ни сети, ни чтения файлов. Данные условные, секретов и настоящих людей нет.

/** Что знает экран, когда список не загрузился. */
export type OshibkaVhod = {
  /** Список не пришёл (ответ ручки — отказ или обрыв). Если `false`, это не состояние «oshibka». */
  zagruzkaUpala: boolean;
  /** Отметки «Ок» и «Брак» сохранены на сервере. Пока это не подтверждено, экран не вправе писать «отметки целы». */
  otmetkiCely: boolean;
  /** Сырое сообщение сервера или сети (код, адрес, стек). На экран не попадает никогда: владельцу нужны слова, а не внутренности. */
  tehnicheskoe: string;
};

export type OshibkaVid = {
  title: string;
  lead: string;
  /** Рамка ошибки. `rol: "alert"` — чтобы читалка экрана прочла её сразу, без фокуса. */
  ramka: { rol: "alert"; zagolovok: string; podskazka: string; deystvie: { t: string; vid: "vtorichnaya" } };
  demo: string;
};

/** Вход, как в макете: список не загрузился, отметки целы; сообщение сервера условное. */
export const OSHIBKA_VHOD: OshibkaVhod = {
  zagruzkaUpala: true,
  otmetkiCely: true,
  tehnicheskoe: "GET /api/lab/mesh-check 503 (upstream timeout)",
};

/** Причины, по которым вход нельзя превратить в экран «oshibka». Пусто — вход годен. */
export function nesoglasovannosti(v: OshibkaVhod): string[] {
  const bed: string[] = [];
  if (!v.zagruzkaUpala) bed.push("список загрузился — это не состояние «oshibka»");
  if (!v.otmetkiCely) bed.push("отметки не подтверждены целыми — «отметки целы» писать нельзя");
  if (typeof v.tehnicheskoe !== "string") bed.push("техническое сообщение — не строка");
  return bed;
}

/** Известные расхождения макета с хорошей практикой: не мешают собрать вид, названы, чтобы их не потерять. */
export function rashozhdeniyaMaketa(): string[] {
  return [
    "«Обновить» в макете — span, а не кнопка: на неё нельзя встать с клавиатуры",
    "над рамкой ошибки остаётся «Ставьте «Ок» или «Брак».», хотя ставить пока нечего",
  ];
}

/** Вид экрана. Несогласованный вход отклоняется: «отметки целы» не пишем без подтверждения. */
export function sobratOshibku(v: OshibkaVhod): OshibkaVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «oshibka» не согласован: ${bed.join("; ")}`);
  return {
    title: "Проверка мешей",
    lead: "Ставьте «Ок» или «Брак».",
    ramka: {
      rol: "alert",
      zagolovok: "Список не загрузился.",
      podskazka: "Сбой у нас, отметки целы. Не помогло — напишите в чат.",
      deystvie: { t: "Обновить", vid: "vtorichnaya" },
    },
    demo: "Макет · данные условные",
  };
}

/** Основной текст экрана в порядке макета (без меню): так его видит сверка с `izvlecheno.json`. */
export function tekstEkrana(vid: OshibkaVid): string[] {
  return [vid.title, vid.lead, vid.ramka.zagolovok, vid.ramka.podskazka, vid.ramka.deystvie.t, vid.demo];
}
