// Данные состояния «netdannyh» карточки меша на странице «Проверка мешей» (q70, план Астры №373, Z3119): товара нет в снимке магазина — цены, наличия и габаритов нет,
// но «Ок» и «Брак» ставить можно. Источник — макет `maket-vse/vozdukh/q70/maket.html` (блок `NETDANNYH`, меню админа из `Ramka`) и строки из
// `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, состояние netdannyh); «Макет · данные условные»: настоящих людей, адресов и ключей здесь нет.
// Страницу не трогаем: это чистая функция «входные данные → ожидаемый вид», на неё опираются будущие проверки экрана (e2e, сравнение кадров).
//
// Предсказуемость: вид выводится только из входных данных. «netdannyh» — когда товара нет в снимке магазина И цена, наличие, габариты пусты (все три).
// Товар есть в снимке — это обычная карточка, а не «нет данных»; товара нет, но какое-то поле заполнено — противоречие; в обоих случаях ошибка, а не «нет данных магазина».

export type MenyuGruppa = { nazvanie: string; punkty: string[] };
export type ZapisIstorii = { tekst: string; kogda: string };

export type NetDannyhVhod = {
  nomer: number;
  nazvanie: string;
  magazin: string;
  popytka: number;
  /** Статус решения над моделью. */
  status: string;
  /** Снимок магазина: есть ли в нём этот товар и от какого числа снимок. */
  snimok: { tovar_est: boolean; ot: string };
  /** Поля товара из снимка; `null` — данных нет. */
  tovar: { cena: string | null; nalichie: string | null; gabarity: string | null };
  istoriya: ZapisIstorii[];
  menyu: MenyuGruppa[];
  tekushchij: string;
  akkaunt: { imya: string; dostup: string };
};

export const MENYU_ADMINA: MenyuGruppa[] = [
  { nazvanie: "Админ", punkty: ["Обзор", "Партнёры", "Счета", "Подписки", "Комиссии", "Все загрузки", "Журнал просмотров", "Ссылки покупателей"] },
  { nazvanie: "Каталог", punkty: ["Магазины", "Группы товаров", "Правила по группам", "Экзамен планов", "Разметка стилей", "Проверка мешей", "Проверка вырезок", "Некорректные планы"] },
  { nazvanie: "Справка", punkty: ["Инструкция для программиста", "Как завести партнёра"] },
];

/** Вход состояния из макета: меш №7 «Стул Остин, дуб» (Hoff, попытка 1), ждёт проверки; в снимке Hoff от 30 дек товара нет; истории нет. */
export const NETDANNYH_VHOD: NetDannyhVhod = {
  nomer: 7,
  nazvanie: "Стул Остин, дуб",
  magazin: "Hoff",
  popytka: 1,
  status: "ждёт проверки",
  snimok: { tovar_est: false, ot: "30 дек" },
  tovar: { cena: null, nalichie: null, gabarity: null },
  istoriya: [],
  menyu: MENYU_ADMINA,
  tekushchij: "Проверка мешей",
  akkaunt: { imya: "Владелец", dostup: "полный доступ" },
};

export type NetDannyhVid = {
  sostoyanie: "netdannyh";
  nazad: string;
  zagolovok: string;
  podpis: string;
  status: string;
  /** «Ок» и «Брак» доступны всегда, даже без данных магазина. */
  knopki: { ok: string; brak: string; dostupny: boolean };
  chto_ne_tak: { podpis: string; podskazka: string };
  tovar: { zagolovok: string; pomet: string; poyasnenie: string; polya: { podpis: string; znachenie: string }[] };
  put_v_3d: { zagolovok: string; tekst: string };
  istoriya: { zagolovok: string; pusto: string | null; zapisi: ZapisIstorii[] };
  menyu: { logo: string; gruppy: { nazvanie: string; punkty: { nazvanie: string; tekushchij: boolean }[] }[]; akkaunt: { imya: string; dostup: string; vyhod: string } };
  /** Видимый текст ПОДРЯД, как его извлекает сверка макета (`izvlecheno.json`): меню, потом страница; прочерки «—» извлечение не берёт; без служебных строк макета («Макет · данные условные», «Меню»). */
  tekst: string[];
};

/** Ожидаемый вид карточки меша без данных магазина. Бросает `RangeError`, если это не «netdannyh». */
export function netDannyh(vhod: NetDannyhVhod = NETDANNYH_VHOD): NetDannyhVid {
  if (!Number.isInteger(vhod.nomer) || vhod.nomer < 1) throw new RangeError(`Номер меша ${vhod.nomer} — не целое положительное`);
  if (!Number.isInteger(vhod.popytka) || vhod.popytka < 1) throw new RangeError(`Попытка ${vhod.popytka} — не целое положительное`);
  if (vhod.snimok.tovar_est) throw new RangeError("Товар есть в снимке магазина — это обычная карточка, а не «нет данных магазина»");
  const zapolneno = Object.entries(vhod.tovar).filter(([, v]) => v !== null).map(([k]) => k);
  if (zapolneno.length > 0) throw new RangeError(`Товара нет в снимке, но заполнено: ${zapolneno.join(", ")}`);
  const punkty = vhod.menyu.flatMap((g) => g.punkty);
  if (!punkty.includes(vhod.tekushchij)) throw new RangeError(`Нет пункта меню «${vhod.tekushchij}»`);
  const menyu = {
    logo: "RemLab Админ",
    gruppy: vhod.menyu.map((g) => ({ nazvanie: g.nazvanie, punkty: g.punkty.map((p) => ({ nazvanie: p, tekushchij: p === vhod.tekushchij })) })),
    akkaunt: { imya: vhod.akkaunt.imya, dostup: vhod.akkaunt.dostup, vyhod: "Выйти" },
  };
  const nazad = `‹ ${vhod.tekushchij}`;
  const zagolovok = `#${vhod.nomer} · ${vhod.nazvanie}`;
  const podpis = `${vhod.magazin} · попытка ${vhod.popytka}`;
  const knopki = { ok: "✓ Ок", brak: "✕ Брак", dostupny: true };
  const chto_ne_tak = { podpis: "Что не так", podskazka: "Опишите брак" };
  const tovar = {
    zagolovok: "Товар",
    pomet: "нет данных магазина",
    poyasnenie: `Товара нет в снимке ${vhod.magazin} от ${vhod.snimok.ot}. «Ок» и «Брак» ставить можно.`,
    polya: [{ podpis: "Цена", znachenie: "—" }, { podpis: "Наличие", znachenie: "—" }, { podpis: "Габариты", znachenie: "—" }],
  };
  const put_v_3d = { zagolovok: "Путь в 3D", tekst: "Нет данных магазина" };
  const istoriya = {
    zagolovok: "История",
    pusto: vhod.istoriya.length === 0 ? "Отметок ещё не было." : null,
    zapisi: vhod.istoriya.map((z) => ({ ...z })),
  };
  const tekst = [
    menyu.logo,
    ...menyu.gruppy.flatMap((g) => [g.nazvanie, ...g.punkty.map((p) => p.nazvanie)]),
    menyu.akkaunt.imya, `${menyu.akkaunt.dostup} ·`, menyu.akkaunt.vyhod,
    nazad, zagolovok, podpis, vhod.status, knopki.ok, knopki.brak, chto_ne_tak.podpis, chto_ne_tak.podskazka,
    tovar.zagolovok, tovar.pomet, tovar.poyasnenie, ...tovar.polya.map((p) => p.podpis),
    put_v_3d.zagolovok, put_v_3d.tekst,
    istoriya.zagolovok, ...(istoriya.pusto ? [istoriya.pusto] : istoriya.zapisi.flatMap((z) => [z.tekst, z.kogda])),
  ];
  return { sostoyanie: "netdannyh", nazad, zagolovok, podpis, status: vhod.status, knopki, chto_ne_tak, tovar, put_v_3d, istoriya, menyu, tekst };
}
