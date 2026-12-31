// Z3093 (план Астры №157, тип А, M4 «Магазины», состояние `kategorii`): данные состояния «товары магазина, открыта категория Столы › Журнальные».
// Источники строк и чисел: `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m4, состояние kategorii) и макет `maket-vse/vozdukh/m4/maket.html`
// (дерево `T`, магазин `hoff.ru`, товары `PROD`, листок категорий `SHEET`). Данные условные, как и в самом макете («Макет · данные условные»):
// ни секретов, ни настоящих людей, ни записей из рабочей базы; артикулы и цены — вымышленные из макета.
//
// Что здесь: ВХОД (`KATEGORII_VHOD` — только числа и признаки, готовых подписей нет), ФУНКЦИЯ `sobratKategorii` (чистая: тот же вход → тот же вид,
// без часов, случайности и сети) и ПРОВЕРКА СОГЛАСОВАННОСТИ входа `nesoglasovannosti` (сумма категорий = всего товаров, статусы 3D = всего,
// строка «1–20 из N» = число товаров открытой категории). Страницу и чужие фикстуры файл не трогает; в боевой код не импортируется.

export type Plashka = { t: string; c: "ok" | "wa" | "er" | "gr" };

export type KategoriyaVhod = { name: string; count: number; children: ReadonlyArray<{ name: string; count: number }> };

export type TovarVhod = {
  name: string;
  article: string;
  priceRub: number;
  /** Фото загрузилось; `false` — на миниатюре подпись «фото не загрузилось». */
  foto: boolean;
  /** Есть модель для 3D; `false` — на миниатюре подпись «модели нет». */
  model3d: boolean;
  nalichie: "est" | "net" | "nd";
  model: "est" | "godna" | "ne-godna";
  /** Подпись под плашкой модели: «Проверен», «Ожидает переделки», «нет габаритов» и т. п. */
  proverka: string;
};

export type KategoriiVhod = {
  shop: {
    name: string;
    status: "karantin" | "uspekh";
    lead: string;
    /** «30.12 06:00» — после слов «Данные на». */
    updated: string;
    tovarov: number;
    aktivnyh: number;
    /** `null` — «нет данных». */
    vNalichii: number | null;
    modelEst: number;
    modelPrinyato: number;
    godnyh: number;
    negodnyh: number;
    nenuzhnyh: number;
    fidov: number;
  };
  tree: ReadonlyArray<KategoriyaVhod>;
  open: string;
  cur: string;
  nalichieFiltr: string;
  stranica: { from: number; razmer: number };
  tovary: ReadonlyArray<TovarVhod>;
};

export type Stroka = { name: string; count: string; level: 0 | 1; current: boolean; arrow: "" | "›" | "⌄"; empty: boolean };

export type KategoriiVid = {
  back: string;
  shop: { name: string; pill: Plashka; lead: string; site: string };
  fresh: string;
  stats: ReadonlyArray<{ label: string; value: string; note?: string }>;
  tabs: ReadonlyArray<{ label: string; count: string; on: boolean }>;
  tree: { title: string; rows: ReadonlyArray<Stroka> };
  filtry: { search: string; selects: ReadonlyArray<string>; gruppa: ReadonlyArray<string>; aktivnaya: string; chips: ReadonlyArray<string>; sbros: string; hint: string };
  tablica: {
    heads: ReadonlyArray<string>;
    rows: ReadonlyArray<{ name: string; sub: string; nalichie: Plashka; model: Plashka; proverka: string }>;
    miniatyury: ReadonlyArray<string>;
  };
  pager: { text: string; back: string; forward: string };
  /** Листок категорий (экраны уже ПК): заголовок, то же дерево, две кнопки. */
  listok: { title: string; rows: ReadonlyArray<Stroka>; acts: ReadonlyArray<string> };
  demo: string;
};

/** Число с пробелом тысяч: 23009 → «23 009». Обычный пробел, как в макете (не неразрывный). */
export function gruppa(n: number): string {
  const s = String(Math.trunc(Math.abs(n)));
  const out = s.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return n < 0 ? `−${out}` : out;
}

const NALICHIE: Record<TovarVhod["nalichie"], Plashka> = { est: { t: "Есть", c: "ok" }, net: { t: "Нет", c: "gr" }, nd: { t: "Нет данных", c: "gr" } };
const MODEL: Record<TovarVhod["model"], Plashka> = { est: { t: "Модель есть", c: "ok" }, godna: { t: "Годен", c: "wa" }, "ne-godna": { t: "Не годен", c: "er" } };
const STATUS: Record<KategoriiVhod["shop"]["status"], Plashka> = { karantin: { t: "Карантин", c: "wa" }, uspekh: { t: "Успех", c: "ok" } };

/** Вход состояния «kategorii»: числа и признаки из макета M4 (магазин hoff.ru, открыто Столы › Журнальные). */
export const KATEGORII_VHOD: KategoriiVhod = {
  shop: {
    name: "hoff.ru",
    status: "karantin",
    lead: "фид принят не полностью",
    updated: "30.12 06:00",
    tovarov: 23009,
    aktivnyh: 16774,
    vNalichii: null,
    modelEst: 740,
    modelPrinyato: 12,
    godnyh: 6205,
    negodnyh: 9829,
    nenuzhnyh: 6235,
    fidov: 2,
  },
  tree: [
    { name: "Диваны", count: 1240, children: [{ name: "Прямые", count: 640 }, { name: "Угловые", count: 410 }, { name: "Диван-кровати", count: 190 }] },
    { name: "Кресла", count: 980, children: [{ name: "Кресла-кровати", count: 120 }, { name: "Кресла-качалки", count: 0 }] },
    { name: "Столы", count: 3120, children: [{ name: "Обеденные", count: 1480 }, { name: "Журнальные", count: 1090 }, { name: "Письменные", count: 550 }] },
    { name: "Стулья", count: 2760, children: [] },
    { name: "Кровати", count: 1310, children: [] },
    { name: "Шкафы", count: 2940, children: [] },
    { name: "Без категории", count: 10659, children: [] },
  ],
  open: "Столы",
  cur: "Журнальные",
  nalichieFiltr: "есть",
  stranica: { from: 1, razmer: 20 },
  tovary: [
    { name: "Диван угловой Нордик левый", article: "NRD-5521", priceRub: 71300, foto: true, model3d: true, nalichie: "est", model: "est", proverka: "Проверен" },
    { name: "Диван-кровать Мелоди серый", article: "MLD-2204", priceRub: 38490, foto: true, model3d: true, nalichie: "net", model: "est", proverka: "Ожидает переделки" },
    { name: "Стул Виндзор, дуб", article: "WND-0118", priceRub: 8990, foto: true, model3d: true, nalichie: "est", model: "est", proverka: "Ожидает проверки" },
    { name: "Диван Скандик 3-местный", article: "SKD-7710", priceRub: 52000, foto: false, model3d: false, nalichie: "est", model: "godna", proverka: "ждёт стилей" },
    { name: "Диван угловой Лофт", article: "LFT-3300", priceRub: 64900, foto: true, model3d: false, nalichie: "nd", model: "ne-godna", proverka: "нет габаритов" },
  ],
};

/** Что не сходится во входе; пусто — вход согласован. Каждая строка называет, что именно и какие числа. */
export function nesoglasovannosti(v: KategoriiVhod): string[] {
  const bed: string[] = [];
  const s = v.shop;
  const summa = v.tree.reduce((a, k) => a + k.count, 0);
  if (summa !== s.tovarov) bed.push(`сумма категорий верхнего уровня ${summa} ≠ товаров магазина ${s.tovarov}`);
  const status3d = s.modelEst + s.godnyh + s.negodnyh + s.nenuzhnyh;
  if (status3d !== s.tovarov) bed.push(`«Модель есть» + «Годен» + «Не годен» + «Не нужна» = ${status3d} ≠ товаров магазина ${s.tovarov}`);
  if (s.modelPrinyato > s.modelEst) bed.push(`принято моделей ${s.modelPrinyato} больше, чем «Модель есть» ${s.modelEst}`);
  if (s.aktivnyh > s.tovarov) bed.push(`активных ${s.aktivnyh} больше, чем товаров ${s.tovarov}`);
  for (const k of v.tree) {
    const deti = k.children.reduce((a, c) => a + c.count, 0);
    if (deti > k.count) bed.push(`в «${k.name}» подкатегории дают ${deti}, а всего ${k.count}`);
  }
  const verh = v.tree.find((k) => k.name === v.open);
  if (!verh) bed.push(`открытой категории «${v.open}» нет в дереве`);
  else if (!verh.children.some((c) => c.name === v.cur)) bed.push(`в «${v.open}» нет подкатегории «${v.cur}»`);
  if (new Set(v.tree.map((k) => k.name)).size !== v.tree.length) bed.push("названия категорий верхнего уровня повторяются");
  if (v.stranica.razmer < 1 || v.stranica.from < 1) bed.push("страница: размер и начало должны быть не меньше 1");
  const kolvo = verh?.children.find((c) => c.name === v.cur)?.count;
  if (kolvo !== undefined && v.stranica.from > Math.max(kolvo, 1)) bed.push(`страница начинается с ${v.stranica.from}, а товаров в категории ${kolvo}`);
  return bed;
}

function stroki(tree: KategoriiVhod["tree"], open: string, cur: string): Stroka[] {
  const out: Stroka[] = [{ name: "Все товары", count: gruppa(tree.reduce((a, k) => a + k.count, 0)), level: 0, current: !cur && open === "", arrow: "", empty: false }];
  for (const k of tree) {
    out.push({ name: k.name, count: gruppa(k.count), level: 0, current: k.name === open && !cur, arrow: k.children.length ? (k.name === open ? "⌄" : "›") : "", empty: false });
    if (k.name === open) for (const c of k.children) out.push({ name: c.name, count: gruppa(c.count), level: 1, current: c.name === cur, arrow: "", empty: c.count === 0 });
  }
  return out;
}

/** Собирает вид состояния из входа. Чистая функция; несогласованный вход — ошибка со списком причин, а не молчаливо неверный экран. */
export function sobratKategorii(v: KategoriiVhod): KategoriiVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «kategorii» не согласован: ${bed.join("; ")}`);
  const s = v.shop;
  const verh = v.tree.find((k) => k.name === v.open)!;
  const kolvo = verh.children.find((c) => c.name === v.cur)!.count;
  const putKategorii = `${v.open} › ${v.cur}`;
  const rows = stroki(v.tree, v.open, v.cur);
  const to = Math.min(v.stranica.from + v.stranica.razmer - 1, kolvo);
  return {
    back: "‹ Магазины",
    shop: { name: s.name, pill: STATUS[s.status], lead: s.lead, site: "Сайт ↗" },
    fresh: `Данные на ${s.updated}`,
    stats: [
      { label: "Товаров", value: gruppa(s.tovarov) },
      { label: "Активных", value: gruppa(s.aktivnyh) },
      { label: "В наличии", value: s.vNalichii === null ? "—" : gruppa(s.vNalichii), ...(s.vNalichii === null ? { note: "нет данных" } : {}) },
      { label: "Модель есть", value: gruppa(s.modelEst), note: `принято ${s.modelPrinyato}` },
      { label: "Годен", value: gruppa(s.godnyh) },
      { label: "Не годен", value: gruppa(s.negodnyh) },
      { label: "Не нужна", value: gruppa(s.nenuzhnyh) },
    ],
    tabs: [
      { label: "Товары", count: gruppa(s.tovarov), on: true },
      { label: "Фиды", count: String(s.fidov), on: false },
    ],
    tree: { title: "Категории", rows },
    filtry: {
      search: "⌕ Название или артикул",
      selects: ["Фид: все", "Наличие: все", "Проверка: все"],
      gruppa: ["Все", "Модель есть", "Годен", "Не годен", "Не нужна"],
      aktivnaya: "Все",
      chips: [`Категория: ${putKategorii} ×`, `Наличие: ${v.nalichieFiltr} ×`],
      sbros: "Сбросить всё",
      hint: "Путь в 3D: ✓ пройдено · ! замечание · · ещё нет",
    },
    tablica: {
      heads: ["Товар", "Наличие", "Путь в 3D", "3D и проверка"],
      rows: v.tovary.map((t) => ({
        name: t.name,
        sub: `${t.article} · ${gruppa(t.priceRub)} ₽`,
        nalichie: NALICHIE[t.nalichie],
        model: MODEL[t.model],
        proverka: t.proverka,
      })),
      // На миниатюрах без фото или без модели — подписи для читалки экрана, по порядку товаров: сперва фото, затем модель.
      miniatyury: v.tovary.flatMap((t) => [...(t.foto ? [] : ["фото не загрузилось"]), ...(t.model3d ? [] : ["модели нет"])]),
    },
    pager: { text: `${v.stranica.from}–${to} из ${gruppa(kolvo)}`, back: "Назад", forward: "Вперёд" },
    listok: { title: "Категории", rows, acts: ["Сбросить", `Показать ${gruppa(kolvo)} товаров`] },
    demo: "Макет · данные условные",
  };
}

/**
 * Основной текст экрана в порядке чтения — как его выбирает `izvlecheno.json` (без самих чисел в счётчиках и без подписей-подсказок): так вид
 * сверяется с извлечением из макета строка в строку.
 */
export function tekstEkrana(vid: KategoriiVid): string[] {
  const out: string[] = [vid.back, vid.shop.name, vid.shop.pill.t, vid.shop.lead, vid.shop.site, vid.fresh];
  for (const st of vid.stats) out.push(st.label, ...(st.note ? [st.note] : []));
  for (const t of vid.tabs) out.push(t.label);
  out.push(vid.tree.title, ...vid.tree.rows.map((r) => r.name));
  const f = vid.filtry;
  out.push(f.search, ...f.selects, ...f.gruppa, ...f.chips, f.sbros, f.hint, ...vid.tablica.heads);
  for (const r of vid.tablica.rows) out.push(r.name, r.sub, r.nalichie.t, r.model.t, r.proverka);
  out.push(vid.pager.text, vid.pager.back, vid.pager.forward);
  return out;
}
