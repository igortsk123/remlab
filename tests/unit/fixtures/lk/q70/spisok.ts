// Z3109 (план Астры №358, тип А, q70 «Проверка мешей», состояние `spisok`): данные состояния «Список карточек, крупно, раздел «Все товары»».
// Источники строк и чисел: `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, состояние spisok) и макет `maket-vse/vozdukh/q70/maket.html`
// (константы `SUM`, `BATCH`, `CHIPS`, `FLT`, `MK`, `LIST`). Данные условные, как и в самом макете («Макет · данные условные»): ни секретов, ни настоящих людей,
// ни записей из рабочей базы; названия, цены и число проверенных — вымышленные из макета. Имя «Анна» — подпись из макета, живого человека за ней нет.
//
// Что здесь: ВХОД (`SPISOK_VHOD` — только числа и признаки, готовых подписей нет), ФУНКЦИЯ `sobratSpisok` (чистая: тот же вход → тот же вид, без часов,
// случайности и сети), ПРОВЕРКА СОГЛАСОВАННОСТИ входа `nesoglasovannosti` и список ИЗВЕСТНЫХ РАСХОЖДЕНИЙ САМОГО МАКЕТА `rashozhdeniyaMaketa`
// (страница «1–20» и партия «с 41 по 60» в макете показаны одновременно; «просмотрено, но не решено» больше, чем непроверенных).
// Страницу и чужие фикстуры файл не трогает; в боевой код не импортируется. Пустой список, «не найдено» и «ошибка» — отдельные состояния макета (`pusto`,
// `nenajdeno`, `oshibka`), здесь не собираются: пустой список считается несогласованным входом, а не молчаливо пустым экраном.

export type Plashka = { t: string; c: "ok" | "wa" | "er" | "gr" };

export type RazdelVhod = { name: string; checked: number; total: number };

export type KartochkaVhod = {
  /** Номер «#N» в сплошном списке. */
  rank: number;
  name: string;
  shop: string;
  priceRub: number;
  vNalichii: boolean;
  /** Ширина × глубина × высота, см; `null` — габаритов нет («габариты —»). */
  gabarity: { w: number; d: number; h: number } | null;
  /** «Путь в 3D N из M»: сколько шагов пройдено и сколько всего. */
  put3d: { done: number; of: number };
  /** Итог по карточке: ждёт проверки · брак (с номером переделки) · проверен (кем и когда). */
  itog:
    | { vid: "zhdet" }
    | { vid: "brak"; popytka: number; iz: number }
    | { vid: "proveren"; kto: string; kogda: string };
};

export type SpisokVhod = {
  /** Всего карточек в реестре. */
  total: number;
  /** Проверено («Ок» или «Брак»). */
  checked: number;
  /** Число из подсказки «Просмотрено, но не решено: N». */
  prosmotrenoNeResheno: number;
  /** Партия 3D: номер, сколько всего, размер и диапазон «с … по …». */
  partiya: { nomer: number; iz: number; razmer: number; ot: number; do: number; na3DServere: boolean };
  /** Разделы-чипы выше списка: «проверено / всего». */
  razdely: ReadonlyArray<RazdelVhod>;
  /** Страница списка: с какой по счёту карточки и сколько на странице. */
  stranica: { from: number; razmer: number };
  kartochki: ReadonlyArray<KartochkaVhod>;
};

export type SpisokVid = {
  title: string;
  lead: string;
  svodka: { proveheno: string; iz: string; procent: number; podskazka: string };
  partiya: { plashka: Plashka | null; nazvanie: string; dalshe: string; podskazka: string };
  chips: ReadonlyArray<{ name: string; count: string; on: boolean }>;
  filtry: { gruppa: ReadonlyArray<string>; aktivnaya: string; magazin: string; search: string; vid: ReadonlyArray<string>; aktivnyjVid: string };
  kartochki: ReadonlyArray<{ title: string; itog: Plashka; deystviya: ReadonlyArray<string>; stroka1: string; stroka2: string; podrobnee: string }>;
  pager: { text: string; back: string; backOtklyuchena: boolean; forward: string };
  demo: string;
};

/** Число с пробелом тысяч: 1236 → «1 236». Обычный пробел, как в макете (не неразрывный). */
export function gruppa(n: number): string {
  const s = String(Math.trunc(Math.abs(n)));
  const out = s.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return n < 0 ? `−${out}` : out;
}

/** Целые проценты, половина — вверх; без плавающей точки. 412 из 1 236 → 33. */
export function procent(chast: number, vsego: number): number {
  return Math.floor((chast * 200 + vsego) / (2 * vsego));
}

/** Вход состояния «spisok»: числа и карточки из макета q70 (раздел «Все товары», партия 3, первая страница списка). */
export const SPISOK_VHOD: SpisokVhod = {
  total: 1236,
  checked: 412,
  prosmotrenoNeResheno: 980,
  partiya: { nomer: 3, iz: 62, razmer: 20, ot: 41, do: 60, na3DServere: true },
  razdely: [
    { name: "Диваны", checked: 38, total: 120 },
    { name: "Кресла", checked: 12, total: 64 },
    { name: "Столы", checked: 140, total: 210 },
    { name: "Стулья", checked: 96, total: 180 },
    { name: "Кровати", checked: 51, total: 118 },
    { name: "Шкафы", checked: 75, total: 544 },
  ],
  stranica: { from: 1, razmer: 20 },
  kartochki: [
    { rank: 4, name: "Стул Виндзор, дуб", shop: "Hoff", priceRub: 8990, vNalichii: true, gabarity: { w: 52, d: 50, h: 80 }, put3d: { done: 5, of: 5 }, itog: { vid: "zhdet" } },
    { rank: 5, name: "Диван-кровать Мелоди серый", shop: "Divan.ru", priceRub: 38490, vNalichii: false, gabarity: { w: 204, d: 92, h: 88 }, put3d: { done: 5, of: 5 }, itog: { vid: "brak", popytka: 2, iz: 3 } },
    { rank: 6, name: "Диван угловой Нордик левый", shop: "Hoff", priceRub: 71300, vNalichii: true, gabarity: null, put3d: { done: 4, of: 5 }, itog: { vid: "proveren", kto: "Анна", kogda: "30 дек" } },
  ],
};

const celoe = (n: number) => Number.isInteger(n) && n >= 0;

/** Что не сходится во входе; пусто — вход согласован. Каждая строка называет, что именно и какие числа. */
export function nesoglasovannosti(v: SpisokVhod): string[] {
  const bed: string[] = [];
  const chisla: Array<[string, number]> = [
    ["всего карточек", v.total], ["проверено", v.checked], ["просмотрено, но не решено", v.prosmotrenoNeResheno],
    ["номер партии", v.partiya.nomer], ["партий всего", v.partiya.iz], ["размер партии", v.partiya.razmer], ["начало партии", v.partiya.ot], ["конец партии", v.partiya.do],
    ["начало страницы", v.stranica.from], ["размер страницы", v.stranica.razmer],
  ];
  for (const r of v.razdely) chisla.push([`«${r.name}»: проверено`, r.checked], [`«${r.name}»: всего`, r.total]);
  for (const [nm, n] of chisla) if (!celoe(n)) bed.push(`${nm}: ${n} — должно быть целое не меньше нуля`);
  if (bed.length) return bed;   // дальше числа сравниваем только когда они целые
  if (v.total === 0 || v.kartochki.length === 0) bed.push("в списке нет карточек — это состояние «pusto», здесь оно не собирается");
  if (v.checked > v.total) bed.push(`проверено ${v.checked} больше, чем всего карточек ${v.total}`);
  for (const r of v.razdely) if (r.checked > r.total) bed.push(`в «${r.name}» проверено ${r.checked} из ${r.total}`);
  if (new Set(v.razdely.map((r) => r.name)).size !== v.razdely.length) bed.push("названия разделов повторяются");
  const summaVsego = v.razdely.reduce((a, r) => a + r.total, 0);
  const summaProv = v.razdely.reduce((a, r) => a + r.checked, 0);
  if (summaVsego > v.total) bed.push(`разделы дают ${summaVsego} карточек, а всего ${v.total}`);
  if (summaProv > v.checked) bed.push(`в разделах проверено ${summaProv}, а всего проверено ${v.checked}`);
  const p = v.partiya;
  if (p.razmer < 1 || v.stranica.razmer < 1 || p.nomer < 1 || v.stranica.from < 1) bed.push("партия и страница: размер, номер и начало должны быть не меньше 1");
  else if (v.total > 0) {
    if (p.iz !== Math.ceil(v.total / p.razmer)) bed.push(`партий всего ${p.iz}, а при размере ${p.razmer} и ${v.total} карточках их ${Math.ceil(v.total / p.razmer)}`);
    if (p.nomer > p.iz) bed.push(`номер партии ${p.nomer} больше, чем партий всего ${p.iz}`);
    if (p.ot !== (p.nomer - 1) * p.razmer + 1) bed.push(`партия ${p.nomer} начинается с ${p.ot}, а должна с ${(p.nomer - 1) * p.razmer + 1}`);
    if (p.do !== Math.min(p.nomer * p.razmer, v.total)) bed.push(`партия ${p.nomer} кончается на ${p.do}, а должна на ${Math.min(p.nomer * p.razmer, v.total)}`);
    if (v.stranica.from > v.total) bed.push(`страница начинается с ${v.stranica.from}, а карточек ${v.total}`);
  }
  if (v.kartochki.length > v.stranica.razmer) bed.push(`на странице ${v.kartochki.length} карточек при размере страницы ${v.stranica.razmer}`);
  if (new Set(v.kartochki.map((k) => k.rank)).size !== v.kartochki.length) bed.push("номера карточек на странице повторяются");
  for (const k of v.kartochki) {
    if (!celoe(k.rank) || k.rank < 1) bed.push(`у карточки «${k.name}» номер ${k.rank} — должен быть целым не меньше 1`);
    if (!celoe(k.priceRub)) bed.push(`у карточки #${k.rank} цена ${k.priceRub} — должна быть целой не меньше нуля`);
    if (!k.name.trim() || !k.shop.trim()) bed.push(`у карточки #${k.rank} не названы товар или магазин`);
    if (k.gabarity && ![k.gabarity.w, k.gabarity.d, k.gabarity.h].every((x) => Number.isInteger(x) && x > 0)) bed.push(`у карточки #${k.rank} габариты должны быть целыми больше нуля`);
    if (!celoe(k.put3d.done) || !celoe(k.put3d.of) || k.put3d.of < 1 || k.put3d.done > k.put3d.of) bed.push(`у карточки #${k.rank} путь в 3D ${k.put3d.done} из ${k.put3d.of} — не сходится`);
    const it = k.itog;
    if (it.vid === "brak" && (!Number.isInteger(it.popytka) || it.popytka < 1 || it.popytka > it.iz)) bed.push(`у карточки #${k.rank} переделка ${it.popytka} из ${it.iz} — не сходится`);
    if (it.vid === "proveren" && (!it.kto.trim() || !it.kogda.trim())) bed.push(`у проверенной карточки #${k.rank} не названы кто и когда`);
  }
  return bed;
}

/**
 * Известные расхождения самого макета (не входа): на одном экране страница списка показана как «1–20 из 1 236», а плашка партии — «с 41 по 60»;
 * номера карточек #4–#6 не лежат в диапазоне партии; «просмотрено, но не решено» больше, чем осталось непроверенных.
 * Функция называет их с числами; сборку вида они не останавливают — вид повторяет макет. Пусто — расхождений нет.
 */
export function rashozhdeniyaMaketa(v: SpisokVhod): string[] {
  const out: string[] = [];
  const to = Math.min(v.stranica.from + v.stranica.razmer - 1, v.total);
  if (v.stranica.from !== v.partiya.ot || to !== v.partiya.do) out.push(`страница списка «${v.stranica.from}–${to}», а плашка партии — «с ${v.partiya.ot} по ${v.partiya.do}»`);
  const vne = v.kartochki.filter((k) => k.rank < v.partiya.ot || k.rank > v.partiya.do).map((k) => `#${k.rank}`);
  if (vne.length) out.push(`карточки ${vne.join(", ")} не лежат в диапазоне партии ${v.partiya.ot}–${v.partiya.do}`);
  const ostalos = v.total - v.checked;
  if (v.prosmotrenoNeResheno > ostalos) out.push(`«просмотрено, но не решено» ${v.prosmotrenoNeResheno}, а непроверенных всего ${ostalos}`);
  return out;
}

function itogPlashka(k: KartochkaVhod): Plashka {
  const it = k.itog;
  if (it.vid === "zhdet") return { t: "ждёт проверки", c: "gr" };
  if (it.vid === "brak") return { t: `брак · переделка ${it.popytka} из ${it.iz}`, c: "wa" };
  return { t: `проверен · ${it.kto}, ${it.kogda}`, c: "ok" };
}

/** Собирает вид состояния из входа. Чистая функция; несогласованный вход — ошибка со списком причин, а не молчаливо неверный экран. */
export function sobratSpisok(v: SpisokVhod): SpisokVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «spisok» не согласован: ${bed.join("; ")}`);
  const pct = procent(v.checked, v.total);
  const to = Math.min(v.stranica.from + v.stranica.razmer - 1, v.total);
  const p = v.partiya;
  return {
    title: "Проверка мешей",
    lead: "Ставьте «Ок» или «Брак».",
    svodka: {
      proveheno: `Проверено ${gruppa(v.checked)}`,
      iz: `из ${gruppa(v.total)}`,
      procent: pct,
      podskazka: `«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: ${gruppa(v.prosmotrenoNeResheno)}. Проверено ${pct} %.`,
    },
    partiya: {
      plashka: p.na3DServere ? { t: "3D на сервере", c: "ok" } : null,
      nazvanie: `Партия ${p.nomer} из ${p.iz}`,
      dalshe: "Следующая партия",
      podskazka: `В партии ${p.razmer} товаров: сейчас с ${p.ot} по ${gruppa(p.do)} из ${gruppa(v.total)}. «3D на сервере» — модели партии уже загружены, их можно крутить.`,
    },
    chips: [{ name: "Все товары", count: `${gruppa(v.checked)}/${gruppa(v.total)}`, on: true }, ...v.razdely.map((r) => ({ name: r.name, count: `${gruppa(r.checked)}/${gruppa(r.total)}`, on: false }))],
    filtry: {
      gruppa: ["Все", "Не проверены", "Брак", "На переделке", "Нужна замена"],
      aktivnaya: "Все",
      magazin: "Магазин: все",
      search: "Название или артикул",
      vid: ["Крупно", "Сеткой"],
      aktivnyjVid: "Крупно",
    },
    kartochki: v.kartochki.map((k) => ({
      title: `#${k.rank} · ${k.name}`,
      itog: itogPlashka(k),
      deystviya: ["✓ Ок", "✕ Брак"],
      stroka1: `${k.shop} · ${gruppa(k.priceRub)} ₽ · ${k.vNalichii ? "в наличии" : "нет в наличии"}`,
      stroka2: `${k.gabarity ? `${k.gabarity.w}×${k.gabarity.d}×${k.gabarity.h} см` : "габариты —"} · путь в 3D ${k.put3d.done} из ${k.put3d.of}`,
      podrobnee: "Подробнее ›",
    })),
    pager: { text: `${v.stranica.from}–${to} из ${gruppa(v.total)}`, back: "Назад", backOtklyuchena: v.stranica.from === 1, forward: "Вперёд" },
    demo: "Макет · данные условные",
  };
}

/**
 * Основной текст экрана в порядке чтения — как его выбирает `izvlecheno.json` (без пунктов бокового меню; счётчики на чипах там не выбраны):
 * так вид сверяется с извлечением из макета строка в строку. Подсказки и подпись поля поиска идут в конце, как в извлечении.
 */
export function tekstEkrana(vid: SpisokVid): string[] {
  const out: string[] = [vid.title, vid.lead, vid.svodka.proveheno.split(" ")[0]!, vid.svodka.iz];
  if (vid.partiya.plashka) out.push(vid.partiya.plashka.t);
  out.push(vid.partiya.nazvanie, vid.partiya.dalshe, ...vid.chips.map((c) => c.name));
  const f = vid.filtry;
  out.push(...f.gruppa, f.magazin, ...f.vid);
  for (const k of vid.kartochki) out.push(k.title, k.itog.t, ...k.deystviya, k.stroka1, k.stroka2, k.podrobnee);
  out.push(vid.pager.back, vid.pager.text, vid.pager.forward, vid.demo);
  out.push(vid.svodka.podskazka, "Подсказка", vid.partiya.podskazka, "Подсказка", f.search, f.search);
  return out;
}
