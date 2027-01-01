// Данные состояния «pusto» страницы «Проверка мешей» (q70, план Астры №364, Z3113): мешей в системе пока нет совсем и фильтры не включены — «Мешей пока нет».
// Источник — макет `maket-vse/vozdukh/q70/maket.html` (блок `EMPTY`, боковое меню админа из `Ramka`) и строки из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, состояние pusto);
// «Макет · данные условные»: настоящих людей, адресов и ключей здесь нет. Страницу не трогаем: это чистая функция «входные данные → ожидаемый вид»,
// на неё опираются будущие проверки экрана (e2e, сравнение кадров).
//
// Предсказуемость: вид выводится только из входных данных. «pusto» — когда мешей 0 и фильтры сброшены. Мешей 0, но фильтры включены — это другое состояние («nenajdeno»: «Ничего не нашлось»),
// мешей больше нуля — это список; в обоих случаях функция бросает ошибку, а не рисует «Мешей пока нет».

export type MenyuGruppa = { nazvanie: string; punkty: string[] };

export type PustoQ70Vhod = {
  /** Сколько мешей в системе (без фильтров). */
  meshej: number;
  /** Включён ли хоть один фильтр (магазин, «Брак», поиск…). */
  filtry_vklyucheny: boolean;
  /** Левое меню админа: группы и пункты — как в каркасе `Ramka`. */
  menyu: MenyuGruppa[];
  /** Пункт меню, на котором стоим. */
  tekushchij: string;
  /** Куда ведёт кнопка пустого состояния (пункт того же меню). */
  knopka_vedet: string;
  akkaunt: { imya: string; dostup: string };
};

export const MENYU_ADMINA: MenyuGruppa[] = [
  { nazvanie: "Админ", punkty: ["Обзор", "Партнёры", "Счета", "Подписки", "Комиссии", "Все загрузки", "Журнал просмотров", "Ссылки покупателей"] },
  { nazvanie: "Каталог", punkty: ["Магазины", "Группы товаров", "Правила по группам", "Экзамен планов", "Разметка стилей", "Проверка мешей", "Проверка вырезок", "Некорректные планы"] },
  { nazvanie: "Справка", punkty: ["Инструкция для программиста", "Как завести партнёра"] },
];

/** Вход состояния из макета: мешей нет, фильтры сброшены, стоим на «Проверка мешей», кнопка ведёт в «Магазины». */
export const PUSTO_Q70_VHOD: PustoQ70Vhod = {
  meshej: 0,
  filtry_vklyucheny: false,
  menyu: MENYU_ADMINA,
  tekushchij: "Проверка мешей",
  knopka_vedet: "Магазины",
  akkaunt: { imya: "Владелец", dostup: "полный доступ" },
};

export type PustoQ70Vid = {
  sostoyanie: "pusto";
  /** Что ВИДНО на странице (кроме меню): заголовок, подпись, пустой блок. */
  zagolovok: string;
  podpis: string;
  pusto: { znak: string; zagolovok: string; tekst: string; knopka: string; vedet: string };
  /** Чего в этом состоянии на странице НЕТ: полоса «Проверено», партия, чипы категорий, фильтры, страницы. */
  net: string[];
  menyu: { logo: string; gruppy: { nazvanie: string; punkty: { nazvanie: string; tekushchij: boolean }[] }[]; akkaunt: { imya: string; dostup: string; vyhod: string } };
  /** Видимый текст ПОДРЯД, как его извлекает сверка макета (`izvlecheno.json`): меню, потом страница; без служебных строк макета («Макет · данные условные», «Меню»). */
  tekst: string[];
};

const SOSTOYANIE_NET = ["Проверено", "Партия", "Следующая партия", "Все товары", "Не проверены", "Сбросить фильтры", "Вперёд"];

/** Ожидаемый вид страницы «Проверка мешей» в состоянии «мешей пока нет». Бросает `RangeError`, если это не оно. */
export function pustoQ70(vhod: PustoQ70Vhod = PUSTO_Q70_VHOD): PustoQ70Vid {
  if (vhod.meshej < 0 || !Number.isInteger(vhod.meshej)) throw new RangeError(`Число мешей ${vhod.meshej} — не целое неотрицательное`);
  if (vhod.meshej > 0) throw new RangeError(`В системе ${vhod.meshej} мешей — это список, а не «Мешей пока нет»`);
  if (vhod.filtry_vklyucheny) throw new RangeError("Фильтры включены — это «Ничего не нашлось», а не «Мешей пока нет»");
  const punkty = vhod.menyu.flatMap((g) => g.punkty);
  if (!punkty.includes(vhod.tekushchij)) throw new RangeError(`Нет пункта меню «${vhod.tekushchij}»`);
  if (!punkty.includes(vhod.knopka_vedet)) throw new RangeError(`Кнопка ведёт в «${vhod.knopka_vedet}», а такого пункта в меню нет`);
  const menyu = {
    logo: "RemLab Админ",
    gruppy: vhod.menyu.map((g) => ({ nazvanie: g.nazvanie, punkty: g.punkty.map((p) => ({ nazvanie: p, tekushchij: p === vhod.tekushchij })) })),
    akkaunt: { imya: vhod.akkaunt.imya, dostup: vhod.akkaunt.dostup, vyhod: "Выйти" },
  };
  const zagolovok = vhod.tekushchij;
  const podpis = "Ставьте «Ок» или «Брак».";
  const pusto = { znak: "◇", zagolovok: "Мешей пока нет", tekst: "Модели появятся, когда конвейер сделает 3D.", knopka: `Открыть «${vhod.knopka_vedet}»`, vedet: vhod.knopka_vedet };
  const tekst = [
    menyu.logo,
    ...menyu.gruppy.flatMap((g) => [g.nazvanie, ...g.punkty.map((p) => p.nazvanie)]),
    menyu.akkaunt.imya, `${menyu.akkaunt.dostup} ·`, menyu.akkaunt.vyhod,
    zagolovok, podpis, pusto.zagolovok, pusto.tekst, pusto.knopka,
  ];
  return { sostoyanie: "pusto", zagolovok, podpis, pusto, net: [...SOSTOYANIE_NET], menyu, tekst };
}
