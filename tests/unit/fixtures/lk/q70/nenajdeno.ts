// Z3115 (план Астры, задача 367, тип А): данные состояния «Ничего не нашлось» экрана «Проверка мешей» (макет q70, состояние nenajdeno).
// Чистая функция: из известных входных данных (сколько проверено, категории, партия, фильтры) получается вид экрана — счётчики, подписи, пустой ответ.
// Без секретов и настоящих людей: «Divan.ru» — магазин из условных данных макета («Макет · данные условные»).
// Источник строк: maket-vse/sverka-en-dannye/izvlecheno.json (q70 → nenajdeno) и vozdukh/q70/maket.html (NOTFOUND, SUM, BATCH, CHIPS, FLT).
// Страницу и чужие фикстуры не трогает; ничего не импортирует — годится и для теста, и для будущей заливки в экран (задачи Б/В).

export interface Q70Kategoriya {
  nazvanie: string;
  proVereno: number;
  vsego: number;
}

export interface Q70VkhodNenajdeno {
  /** Сколько мешей проверено человеком (ставил «Ок» или «Брак»). */
  proVerenoVsego: number;
  /** Просмотрено, но не решено (для подсказки «?» у счётчика). */
  prosmotrenoNeResheno: number;
  kategorii: readonly Q70Kategoriya[];
  /** Товаров в одной партии. */
  razmerPartii: number;
  /** Номер текущей партии, с 1. */
  nomerPartii: number;
  /** 3D партии уже загружены на сервер. */
  partiya3dNaServere: boolean;
  magazin: string;
  /** Единственное известное макету значение фильтра статуса в этом состоянии. */
  status: "brak";
  /** Сколько мешей нашлось по фильтрам: в этом состоянии всегда 0. */
  najdeno: 0;
}

export interface Q70Chip {
  podpis: string;
  schetchik: string;
  aktiven: boolean;
}

export interface Q70Nenajdeno {
  zagolovok: string;
  podzagolovok: string;
  schetchik: { proVereno: string; iz: string; procent: number; podskazka: string };
  partiya: { plashka: string; podpis: string; knopka: string; podskazka: string; ot: number; do: number; vsegoPartij: number };
  chipy: Q70Chip[];
  filtry: {
    status: { podpis: string; aktiven: boolean }[];
    magazin: string;
    poisk: { placeholder: string; ariaLabel: string };
    vid: { podpis: string; aktiven: boolean }[];
  };
  aktivnyeFiltry: { podpis: string; ariaLabel: string }[];
  pustoj: { znachok: string; zagolovok: string; tekst: string; knopka: string };
  primechanie: string;
}

/** Входные данные состояния в макете q70: 412 из 1 236 проверено, партия 3 из 62 по 20, фильтры «Магазин: Divan.ru» + «Брак». */
export const VKHOD_NENAJDENO: Q70VkhodNenajdeno = Object.freeze({
  proVerenoVsego: 412,
  prosmotrenoNeResheno: 980,
  kategorii: Object.freeze([
    { nazvanie: "Диваны", proVereno: 38, vsego: 120 },
    { nazvanie: "Кресла", proVereno: 12, vsego: 64 },
    { nazvanie: "Столы", proVereno: 140, vsego: 210 },
    { nazvanie: "Стулья", proVereno: 96, vsego: 180 },
    { nazvanie: "Кровати", proVereno: 51, vsego: 118 },
    { nazvanie: "Шкафы", proVereno: 75, vsego: 544 },
  ]),
  razmerPartii: 20,
  nomerPartii: 3,
  partiya3dNaServere: true,
  magazin: "Divan.ru",
  status: "brak",
  najdeno: 0,
});

/** Число с тысячами через обычный пробел, как в макете («1 236»): без Intl, чтобы не зависеть от локали машины. */
export function chislo(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

export class Q70VkhodError extends Error {}

function proverit(v: Q70VkhodNenajdeno): { vsego: number } {
  const summaVsego = v.kategorii.reduce((s, k) => s + k.vsego, 0);
  const summaProv = v.kategorii.reduce((s, k) => s + k.proVereno, 0);
  if (v.kategorii.length === 0) throw new Q70VkhodError("нет категорий");
  if (v.kategorii.some((k) => k.proVereno < 0 || k.proVereno > k.vsego)) throw new Q70VkhodError("в категории проверено больше, чем всего");
  if (summaProv !== v.proVerenoVsego) throw new Q70VkhodError(`проверено по категориям ${summaProv}, а всего ${v.proVerenoVsego}`);
  if (!Number.isInteger(v.razmerPartii) || v.razmerPartii < 1) throw new Q70VkhodError("размер партии должен быть целым от 1");
  const partij = Math.ceil(summaVsego / v.razmerPartii);
  if (!Number.isInteger(v.nomerPartii) || v.nomerPartii < 1 || v.nomerPartii > partij) throw new Q70VkhodError(`партия ${v.nomerPartii} вне 1…${partij}`);
  if (v.najdeno !== 0) throw new Q70VkhodError("состояние «ничего не нашлось»: найдено должно быть 0");
  if (!v.magazin.trim()) throw new Q70VkhodError("магазин пуст");
  return { vsego: summaVsego };
}

/** Вид состояния «Ничего не нашлось» по входным данным. Чистая: тот же вход → тот же результат, вход не меняется. */
export function sostoyanieNenajdeno(vkhod: Q70VkhodNenajdeno = VKHOD_NENAJDENO): Q70Nenajdeno {
  const { vsego } = proverit(vkhod);
  const procent = Math.round((vkhod.proVerenoVsego / vsego) * 100);
  const vsegoPartij = Math.ceil(vsego / vkhod.razmerPartii);
  const ot = (vkhod.nomerPartii - 1) * vkhod.razmerPartii + 1;
  const do_ = Math.min(vkhod.nomerPartii * vkhod.razmerPartii, vsego);
  const chipy: Q70Chip[] = [
    { podpis: "Все товары", schetchik: `${chislo(vkhod.proVerenoVsego)}/${chislo(vsego)}`, aktiven: true },
    ...vkhod.kategorii.map((k) => ({ podpis: k.nazvanie, schetchik: `${chislo(k.proVereno)}/${chislo(k.vsego)}`, aktiven: false })),
  ];
  const magazinPodpis = `Магазин: ${vkhod.magazin}`;
  return {
    zagolovok: "Проверка мешей",
    podzagolovok: "Ставьте «Ок» или «Брак».",
    schetchik: {
      proVereno: "Проверено",
      iz: `из ${chislo(vsego)}`,
      procent,
      podskazka: `«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: ${chislo(vkhod.prosmotrenoNeResheno)}. Проверено ${procent} %.`,
    },
    partiya: {
      plashka: vkhod.partiya3dNaServere ? "3D на сервере" : "",
      podpis: `Партия ${vkhod.nomerPartii} из ${vsegoPartij}`,
      knopka: "Следующая партия",
      podskazka: `В партии ${vkhod.razmerPartii} товаров: сейчас с ${chislo(ot)} по ${chislo(do_)} из ${chislo(vsego)}. «3D на сервере» — модели партии уже загружены, их можно крутить.`,
      ot,
      do: do_,
      vsegoPartij,
    },
    chipy,
    filtry: {
      status: ["Все", "Не проверены", "Брак", "На переделке", "Нужна замена"].map((p) => ({ podpis: p, aktiven: p === "Брак" })),
      magazin: magazinPodpis,
      poisk: { placeholder: "Название или артикул", ariaLabel: "Название или артикул" },
      vid: [
        { podpis: "Крупно", aktiven: true },
        { podpis: "Сеткой", aktiven: false },
      ],
    },
    aktivnyeFiltry: [
      { podpis: magazinPodpis, ariaLabel: `Убрать фильтр: магазин ${vkhod.magazin}` },
      { podpis: "Брак", ariaLabel: "Убрать фильтр: брак" },
    ],
    pustoj: { znachok: "⌕", zagolovok: "Ничего не нашлось", tekst: `У ${vkhod.magazin} нет моделей с браком.`, knopka: "Сбросить фильтры" },
    primechanie: "Макет · данные условные",
  };
}

/**
 * Все надписи состояния (кроме левого меню) в том порядке, как их выдаёт izvlecheno.json для q70/nenajdeno:
 * сперва видимый текст сверху вниз, затем атрибуты (подсказки «?», aria-label, placeholder).
 */
export function vseStroki(s: Q70Nenajdeno): string[] {
  const vidimye = [
    s.zagolovok,
    s.podzagolovok,
    s.schetchik.proVereno,
    s.schetchik.iz,
    s.partiya.plashka,
    s.partiya.podpis,
    s.partiya.knopka,
    ...s.chipy.map((c) => c.podpis),
    ...s.filtry.status.map((x) => x.podpis),
    s.filtry.magazin,
    ...s.filtry.vid.map((x) => x.podpis),
    ...s.aktivnyeFiltry.map((x) => x.podpis),
    s.pustoj.zagolovok,
    s.pustoj.tekst,
    s.pustoj.knopka,
    s.primechanie,
  ];
  const atributy = [
    s.schetchik.podskazka,
    "Подсказка",
    s.partiya.podskazka,
    "Подсказка",
    s.filtry.poisk.placeholder,
    s.filtry.poisk.ariaLabel,
    ...s.aktivnyeFiltry.map((x) => x.ariaLabel),
  ];
  return [...vidimye, ...atributy];
}
