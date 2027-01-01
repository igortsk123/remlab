// Данные состояния «drugaya» экрана q70 «Проверка мешей» (Z3121, план Астры № 376, тип А): карточка товара, у которого
// модель готова, но партия ещё не на сервере — вместо 3D виден постер. Строки — из `maket-vse/sverka-en-dannye/izvlecheno.json` (q70 / drugaya)
// и макета `vozdukh/q70` (функция CARD2, DRUGAYA). Только данные и чистые функции: ни страницы, ни сети, ни чтения файлов.
// Данные условные: товар и артикул — из макета, настоящих людей и секретов нет.

/** Шаги пути товара в 3D, по порядку в макете. */
export const SHAGI_PUTI = ["vybor", "foto", "gabarity", "stili", "model"] as const;
export type ShagPuti = (typeof SHAGI_PUTI)[number];

export type ZapisIstorii = { sobytie: string; kogda: string; kto: string };

export type DrugayaVhod = {
  rank: number;
  nazvanie: string;
  magazin: string;
  artikul: string;
  popytka: number;
  priceRub: number;
  vNalichii: boolean;
  gabarity: { w: number; d: number; h: number };
  /** Партия, в которой модель товара. `naServere: false` — её модели ещё не загружены, виден постер (это и есть состояние «drugaya»). */
  partiya: { nomer: number; naServere: boolean };
  /** Сделан ли каждый шаг пути; порядок и число шагов — `SHAGI_PUTI`. */
  put: Record<ShagPuti, boolean>;
  istoriya: ZapisIstorii[];
};

export type DrugayaVid = {
  nazad: string;
  title: string;
  lead: string;
  plashka3d: { t: string; c: "wa" };
  pochemu: string;
  deystviya: [string, string];
  zametka: { podpis: string; podskazka: string };
  tovar: { zagolovok: string; stroki: Array<[string, string]>; ssylka: string };
  put: { zagolovok: string; shagi: string[] };
  istoriya: { zagolovok: string; zapisi: Array<{ t: string; small: string }> };
  demo: string;
};

/** Сколько карточек в партии на экране «Проверка мешей» в макете (в коде — `BATCH_SIZE`, см. `rashozhdeniyaMaketa`). */
export const RAZMER_PARTII_MAKETA = 20;

/** Число с пробелом тысяч, как в макете: 54990 → «54 990». */
export function gruppa(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

/** Вход, как в макете: карточка #9, диван Сканди, партия 5 ещё не на сервере. */
export const DRUGAYA_VHOD: DrugayaVhod = {
  rank: 9,
  nazvanie: "Диван прямой Сканди 180",
  magazin: "Divan.ru",
  artikul: "80419911",
  popytka: 1,
  priceRub: 54990,
  vNalichii: true,
  gabarity: { w: 180, d: 95, h: 84 },
  partiya: { nomer: 5, naServere: false },
  put: { vybor: true, foto: true, gabarity: true, stili: true, model: true },
  istoriya: [{ sobytie: "Модель готова", kogda: "27 дек 04:10", kto: "конвейер" }],
};

const natural = (n: number) => Number.isInteger(n) && n >= 1;

/** Причины, по которым вход нельзя превратить в экран «drugaya». Пусто — вход годен. */
export function nesoglasovannosti(v: DrugayaVhod): string[] {
  const bed: string[] = [];
  if (!natural(v.rank)) bed.push(`номер карточки ${v.rank} — должно быть целое не меньше 1`);
  if (!natural(v.popytka)) bed.push(`попытка ${v.popytka} — должно быть целое не меньше 1`);
  if (!Number.isInteger(v.priceRub) || v.priceRub < 0) bed.push(`цена ${v.priceRub} — целое не меньше нуля; без цены это состояние «netdannyh»`);
  const g = v.gabarity;
  if (![g.w, g.d, g.h].every(natural)) bed.push(`габариты ${g.w}×${g.d}×${g.h} — целые больше нуля; без габаритов это состояние «netdannyh»`);
  if (!/^\d+$/.test(v.artikul)) bed.push(`артикул «${v.artikul}» — только цифры`);
  if (v.nazvanie.trim() === "" || v.magazin.trim() === "") bed.push("не названы товар или магазин");
  if (!natural(v.partiya.nomer)) bed.push(`номер партии ${v.partiya.nomer} — целое не меньше 1`);
  if (v.partiya.naServere) bed.push("модели партии уже на сервере — это состояние «kartochka», а не «drugaya»");
  if (SHAGI_PUTI.some((s) => typeof v.put[s] !== "boolean") || Object.keys(v.put).length !== SHAGI_PUTI.length) bed.push("путь в 3D — ровно пять шагов: выбор, фото, габариты, стили, модель");
  if (v.put.model && !v.istoriya.some((z) => z.sobytie === "Модель готова")) bed.push("шаг «Модель» сделан, а в истории нет записи «Модель готова»");
  if (!v.put.model) bed.push("шаг «Модель» не сделан — «в партии» можно писать только про готовую модель");
  for (const z of v.istoriya) if (z.sobytie.trim() === "" || z.kogda.trim() === "" || z.kto.trim() === "") bed.push("в записи истории не названы событие, время или кто");
  return bed;
}

/** Известные расхождения макета: не мешают собрать вид, названы, чтобы их не потерять. */
export function rashozhdeniyaMaketa(v: DrugayaVhod): string[] {
  const r: string[] = [];
  const poMaketu = Math.ceil(v.rank / RAZMER_PARTII_MAKETA);
  const poKodu = Math.ceil(v.rank / 200);
  if (v.partiya.nomer !== poMaketu) r.push(`карточка #${v.rank} при партии в ${RAZMER_PARTII_MAKETA} товаров лежит в партии ${poMaketu}, а на экране «партия ${v.partiya.nomer}»`);
  if (v.partiya.nomer !== poKodu) r.push(`в коде партия — 200 товаров: карточка #${v.rank} в партии ${poKodu}, а не ${v.partiya.nomer}`);
  r.push("«✓ Ок» и «✕ Брак» в макете — span, а не кнопки; «Опишите брак» — div, а не поле ввода");
  return r;
}

/** Вид экрана. Несогласованный вход отклоняется. */
export function sobratDrugaya(v: DrugayaVhod): DrugayaVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «drugaya» не согласован: ${bed.join("; ")}`);
  const p = v.partiya.nomer;
  const g = v.gabarity;
  return {
    nazad: "‹ Проверка мешей",
    title: `#${v.rank} · ${v.nazvanie}`,
    lead: `${v.magazin} · артикул ${v.artikul} · попытка ${v.popytka}`,
    plashka3d: { t: `3D — в партии ${p}`, c: "wa" },
    pochemu: `Модель партии ${p} ещё не на сервере — виден постер.`,
    deystviya: ["✓ Ок", "✕ Брак"],
    zametka: { podpis: "Что не так", podskazka: "Опишите брак" },
    tovar: {
      zagolovok: "Товар",
      stroki: [
        ["Цена", `${gruppa(v.priceRub)} ₽`],
        ["Наличие", v.vNalichii ? "есть" : "нет"],
        ["Габариты", `${g.w} × ${g.d} × ${g.h} см`],
      ],
      ssylka: `Открыть партию ${p} ›`,
    },
    put: {
      zagolovok: "Путь в 3D",
      shagi: ["Выбор", "Фото", "Габариты", "Стили", `Модель · партия ${p}`],
    },
    istoriya: { zagolovok: "История", zapisi: v.istoriya.map((z) => ({ t: z.sobytie, small: `${z.kogda} · ${z.kto}` })) },
    demo: "Макет · данные условные",
  };
}

/** Основной текст экрана в порядке макета (без меню). */
export function tekstEkrana(vid: DrugayaVid): string[] {
  return [
    vid.nazad, vid.title, vid.lead, vid.plashka3d.t, vid.pochemu, ...vid.deystviya, vid.zametka.podpis, vid.zametka.podskazka,
    vid.tovar.zagolovok, ...vid.tovar.stroki.flat(), vid.tovar.ssylka,
    vid.put.zagolovok, ...vid.put.shagi,
    vid.istoriya.zagolovok, ...vid.istoriya.zapisi.flatMap((z) => [z.t, z.small]),
    vid.demo,
  ];
}
