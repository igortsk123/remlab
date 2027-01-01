// Данные состояния «pusto-tovarov» экрана «Магазин» (M4, план Астры №175, Z3105): в магазине товары есть, а выбранная категория пуста — «Ничего не найдено».
// Источник — макет `maket-vse/vozdukh/m4/maket.html` (состояние `pusto-tovarov`) и строки из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m4); условные данные макета
// («Макет · данные условные»): настоящих людей, адресов и ключей здесь нет. Страницу не трогаем: это чистая функция «входные данные → ожидаемый вид»,
// на неё опираются будущие проверки экрана (e2e, сравнение кадров).
//
// Предсказуемость: вид целиком выводится из входных данных. Пустое состояние выводится ТОЛЬКО когда в выбранной категории товаров 0; иначе — ошибка, а не «тоже пусто».
// Входные данные сверяются между собой: «Модель есть» + «Годен» + «Не годен» + «Не нужна» = «Товаров»; сумма по группам категорий = «Товаров»; товаров в подкатегориях
// не больше, чем в их группе (в макете у «Кресла» 980, а в подкатегориях 120 — остальные лежат в самой группе).

export type PodkategoriyaVhod = { nazvanie: string; tovarov: number };
export type GruppaVhod = { nazvanie: string; tovarov: number; podkategorii: PodkategoriyaVhod[] };

export type PustoTovarovVhod = {
  magazin: { domen: string; status: string; pochemu: string };
  dannye_na: string;
  schetchiki: { tovarov: number; aktivnyh: number; v_nalichii: number | null; model_est: number; model_prinyato: number; goden: number; ne_goden: number; ne_nuzhna: number };
  vkladki: { tovary: number; fidy: number };
  derevo: GruppaVhod[];
  /** Выбранная категория: группа и (необязательно) подкатегория. */
  vybrana: { gruppa: string; podkategoriya: string };
  /** Включённые фильтры-«чипы», кроме категории. */
  nalichie: string;
};

/** Вход состояния из макета: магазин `hoff.ru` (условное имя макета), карантин, выбрана «Кресла › Кресла-качалки» (0 товаров), фильтр «Наличие: есть». */
export const PUSTO_TOVAROV_VHOD: PustoTovarovVhod = {
  magazin: { domen: "hoff.ru", status: "Карантин", pochemu: "фид принят не полностью" },
  dannye_na: "30.12 06:00",
  schetchiki: { tovarov: 23009, aktivnyh: 16774, v_nalichii: null, model_est: 740, model_prinyato: 12, goden: 6205, ne_goden: 9829, ne_nuzhna: 6235 },
  vkladki: { tovary: 23009, fidy: 2 },
  derevo: [
    { nazvanie: "Диваны", tovarov: 1240, podkategorii: [{ nazvanie: "Прямые", tovarov: 640 }, { nazvanie: "Угловые", tovarov: 410 }, { nazvanie: "Диван-кровати", tovarov: 190 }] },
    { nazvanie: "Кресла", tovarov: 980, podkategorii: [{ nazvanie: "Кресла-кровати", tovarov: 120 }, { nazvanie: "Кресла-качалки", tovarov: 0 }] },
    { nazvanie: "Столы", tovarov: 3120, podkategorii: [{ nazvanie: "Обеденные", tovarov: 1480 }, { nazvanie: "Журнальные", tovarov: 1090 }, { nazvanie: "Письменные", tovarov: 550 }] },
    { nazvanie: "Стулья", tovarov: 2760, podkategorii: [] },
    { nazvanie: "Кровати", tovarov: 1310, podkategorii: [] },
    { nazvanie: "Шкафы", tovarov: 2940, podkategorii: [] },
    { nazvanie: "Без категории", tovarov: 10659, podkategorii: [] },
  ],
  vybrana: { gruppa: "Кресла", podkategoriya: "Кресла-качалки" },
  nalichie: "есть",
};

export type StrokaDereva = { nazvanie: string; tovarov: number; uroven: 0 | 1; otkryta: boolean; tekushchaya: boolean };
export type PustoTovarovVid = {
  sostoyanie: "pusto-tovarov";
  shapka: { nazad: string; domen: string; status: string; pochemu: string; sajt: string; dannye_na: string };
  schetchiki: { podpis: string; znachenie: string; primechanie?: string }[];
  vkladki: { podpis: string; chislo: string; aktivna: boolean }[];
  derevo: { zagolovok: string; stroki: StrokaDereva[] };
  filtry: { poisk: string; spiski: string[]; gruppy: { podpis: string; aktivna: boolean }[]; chipy: string[]; sbrosit_vse: string; podskazka: string; knopka_kategorii_na_telefone: string };
  pusto: { zagolovok: string; tekst: string; knopka: string };
  /** Видимый текст экрана ПОДРЯД, как его извлекает сверка макета (`izvlecheno.json`): без чисел — числа лежат в полях выше, — и без служебных строк макета. */
  tekst: string[];
};

/** «23009» → «23 009» (обычный пробел, как в макете). */
export const chislo = (n: number): string => String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");

const SOSTOYANIYA_GRUPP = ["Все", "Модель есть", "Годен", "Не годен", "Не нужна"] as const;

function proverit(v: PustoTovarovVhod): { gruppa: GruppaVhod; podkategoriya: PodkategoriyaVhod | undefined } {
  const s = v.schetchiki;
  if (s.model_est + s.goden + s.ne_goden + s.ne_nuzhna !== s.tovarov) throw new RangeError("«Модель есть» + «Годен» + «Не годен» + «Не нужна» не равно «Товаров»");
  if (s.aktivnyh > s.tovarov) throw new RangeError("Активных больше, чем товаров");
  if (s.model_prinyato > s.model_est) throw new RangeError("Принятых моделей больше, чем «Модель есть»");
  if (v.vkladki.tovary !== s.tovarov) throw new RangeError("Число на вкладке «Товары» не равно «Товаров»");
  if (v.derevo.reduce((a, g) => a + g.tovarov, 0) !== s.tovarov) throw new RangeError("Сумма по группам категорий не равна «Товаров»");
  for (const g of v.derevo) if (g.podkategorii.reduce((a, p) => a + p.tovarov, 0) > g.tovarov) throw new RangeError(`В подкатегориях «${g.nazvanie}» товаров больше, чем в группе`);
  const gruppa = v.derevo.find((g) => g.nazvanie === v.vybrana.gruppa);
  if (!gruppa) throw new RangeError(`Нет группы «${v.vybrana.gruppa}»`);
  const podkategoriya = v.vybrana.podkategoriya ? gruppa.podkategorii.find((p) => p.nazvanie === v.vybrana.podkategoriya) : undefined;
  if (v.vybrana.podkategoriya && !podkategoriya) throw new RangeError(`Нет подкатегории «${v.vybrana.podkategoriya}»`);
  const v_vybrannoj = (podkategoriya ?? gruppa).tovarov;
  if (v_vybrannoj !== 0) throw new RangeError(`В выбранной категории ${v_vybrannoj} товаров — это не пустое состояние`);
  return { gruppa, podkategoriya };
}

/** Ожидаемый вид экрана «Магазин» в состоянии «в категории товаров нет». Бросает `RangeError`, если входные данные противоречат друг другу или категория не пуста. */
export function pustoTovarov(vhod: PustoTovarovVhod = PUSTO_TOVAROV_VHOD): PustoTovarovVid {
  const { gruppa, podkategoriya } = proverit(vhod);
  const s = vhod.schetchiki;
  const put = podkategoriya ? `${gruppa.nazvanie} › ${podkategoriya.nazvanie}` : gruppa.nazvanie;
  const shapka = { nazad: "‹ Магазины", domen: vhod.magazin.domen, status: vhod.magazin.status, pochemu: vhod.magazin.pochemu, sajt: "Сайт ↗", dannye_na: `Данные на ${vhod.dannye_na}` };
  const schetchiki = [
    { podpis: "Товаров", znachenie: chislo(s.tovarov) },
    { podpis: "Активных", znachenie: chislo(s.aktivnyh) },
    { podpis: "В наличии", znachenie: s.v_nalichii === null ? "—" : chislo(s.v_nalichii), ...(s.v_nalichii === null ? { primechanie: "нет данных" } : {}) },
    { podpis: "Модель есть", znachenie: chislo(s.model_est), primechanie: `принято ${s.model_prinyato}` },
    { podpis: "Годен", znachenie: chislo(s.goden) },
    { podpis: "Не годен", znachenie: chislo(s.ne_goden) },
    { podpis: "Не нужна", znachenie: chislo(s.ne_nuzhna) },
  ];
  const vkladki = [{ podpis: "Товары", chislo: chislo(vhod.vkladki.tovary), aktivna: true }, { podpis: "Фиды", chislo: chislo(vhod.vkladki.fidy), aktivna: false }];
  const stroki: StrokaDereva[] = [{ nazvanie: "Все товары", tovarov: s.tovarov, uroven: 0, otkryta: false, tekushchaya: false }];
  for (const g of vhod.derevo) {
    const otkryta = g.nazvanie === gruppa.nazvanie;
    stroki.push({ nazvanie: g.nazvanie, tovarov: g.tovarov, uroven: 0, otkryta, tekushchaya: otkryta && !podkategoriya });
    if (otkryta) for (const p of g.podkategorii) stroki.push({ nazvanie: p.nazvanie, tovarov: p.tovarov, uroven: 1, otkryta: false, tekushchaya: p.nazvanie === podkategoriya?.nazvanie });
  }
  const filtry = {
    poisk: "⌕ Название или артикул",
    spiski: ["Фид: все", "Наличие: все", "Проверка: все"],
    gruppy: SOSTOYANIYA_GRUPP.map((podpis) => ({ podpis, aktivna: podpis === "Все" })),
    chipy: [`Категория: ${put} ×`, `Наличие: ${vhod.nalichie} ×`],
    sbrosit_vse: "Сбросить всё",
    podskazka: "Путь в 3D: ✓ пройдено · ! замечание · · ещё нет",
    knopka_kategorii_na_telefone: `Категория: ${put}`,
  };
  const pusto = { zagolovok: "Ничего не найдено", tekst: "В этой категории товаров нет", knopka: "Сбросить фильтры" };
  const tekst = [
    shapka.nazad, shapka.domen, shapka.status, shapka.pochemu, shapka.sajt, shapka.dannye_na,
    ...schetchiki.flatMap((c) => [c.podpis, ...(c.primechanie ? [c.primechanie] : [])]),
    ...vkladki.map((k) => k.podpis),
    "Категории", ...stroki.map((r) => r.nazvanie),
    filtry.poisk, ...filtry.spiski, ...filtry.gruppy.map((g) => g.podpis), ...filtry.chipy, filtry.sbrosit_vse, filtry.podskazka,
    pusto.zagolovok, pusto.tekst, pusto.knopka,
  ];
  return { sostoyanie: "pusto-tovarov", shapka, schetchiki, vkladki, derevo: { zagolovok: "Категории", stroki }, filtry, pusto, tekst };
}
