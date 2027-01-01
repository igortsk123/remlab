// Данные состояния «v-otvety» экрана M7 «Проверка подключения» (Z3135, план Астры № 643, тип А): все четыре шага пройдены —
// остаток показан, планировка принята, статус «Готово», кнопка «Открыть тур» активна. Строки — из
// `maket-vse/sverka-en-dannye/izvlecheno.json` (m7 / v-otvety) и макета `vozdukh/m7` (V, V_OTVETY, RAW, STEP).
// Только данные и чистые функции: ни страницы, ни сети, ни чтения файлов. Данные условные: компания и номер — из макета.

export type VOtvetyVhod = {
  kompaniya: string;
  /** Лимит пакета, планировок. */
  limit: number;
  /** Остаток до загрузки. */
  ostatokDo: number;
  /** Остаток после загрузки (загрузка тратит одну планировку). */
  ostatokPosle: number;
  /** Размер выбранного файла, МБ. */
  fajlMb: number;
  /** Номер планировки (без пробелов). */
  nomer: string;
  /** Для «v-otvety» — только «ready»: тур открывается. */
  status: "ready";
};

export type Shag = {
  n: 1 | 2 | 3 | 4;
  zagolovok: string;
};

export type VOtvetyVid = {
  title: string;
  lead: string;
  ot: { podpis: string; kompaniya: string };
  ostatok: { zagolovok: string; knopka: string; otvet: string; svodka: string; syroj: string };
  zagruzka: {
    zagolovok: string;
    fajlPodpis: string;
    vybrat: string;
    fajlVybran: string;
    nomerPodpis: string;
    nomerPodskazka: string;
    knopka: string;
    otvet: string;
    svodka: string;
    syroj: string;
  };
  status: { zagolovok: string; podpis: string; nomer: string; knopka: string; otvet: string; svodka: string; syroj: string };
  tur: { zagolovok: string; knopka: string; aktivna: boolean; zametka: string };
  shagi: Shag[];
  demo: string;
  podskazka: string;
  podskazkaAria: string;
};

/** Вход, как в макете. */
export const VOTVETY_VHOD: VOtvetyVhod = {
  kompaniya: "ООО «Ромашка»",
  limit: 200,
  ostatokDo: 142,
  ostatokPosle: 141,
  fajlMb: 2.4,
  nomer: "проверка-20261230-2015",
  status: "ready",
};

/** Размер в МБ с десятичной запятой: 2.4 → «2,4». */
export function mb(x: number): string {
  return String(x).replace(".", ",");
}

const celoeNeOtricatelnoe = (n: number) => Number.isInteger(n) && n >= 0;

/** Причины, по которым вход нельзя превратить в экран «v-otvety». Пусто — вход годен. */
export function nesoglasovannosti(v: VOtvetyVhod): string[] {
  const bed: string[] = [];
  if (v.kompaniya.trim() === "") bed.push("название компании пустое");
  if (!Number.isInteger(v.limit) || v.limit < 1) bed.push(`лимит ${v.limit} — целое не меньше 1`);
  if (!celoeNeOtricatelnoe(v.ostatokDo)) bed.push(`остаток до загрузки ${v.ostatokDo} — целое не меньше 0`);
  if (!celoeNeOtricatelnoe(v.ostatokPosle)) bed.push(`остаток после загрузки ${v.ostatokPosle} — целое не меньше 0`);
  if (v.ostatokDo > v.limit) bed.push(`остаток до загрузки ${v.ostatokDo} больше лимита ${v.limit}`);
  if (v.ostatokDo === 0) bed.push("остаток 0 — загрузить нельзя, это не «v-otvety»");
  else if (v.ostatokPosle !== v.ostatokDo - 1) bed.push(`после загрузки должно остаться ${v.ostatokDo - 1}, а не ${v.ostatokPosle}`);
  if (!(v.fajlMb > 0)) bed.push(`размер файла ${v.fajlMb} МБ — больше 0`);
  if (!/^\S{1,64}$/.test(v.nomer)) bed.push(`номер «${v.nomer}» — от 1 до 64 знаков без пробелов`);
  if (v.status !== "ready") bed.push(`статус «${String(v.status)}» — тур открывается только при «ready»`);
  return bed;
}

/** Известные расхождения макета: не мешают собрать вид, названы, чтобы их не потерять. */
export function rashozhdeniyaMaketa(): string[] {
  return [
    "кнопки («Остаток», «Выбрать файл или фото», «Загрузить планировку», «Статус», «Открыть тур») в макете — span, а не button",
    "поле «Номер · необязательно» и поле «Планировка» в макете — span, а не input",
    "номера шагов 1–4 нарисованы в макете, но в izvlecheno.json их нет",
  ];
}

/** Вид экрана. Несогласованный вход отклоняется. */
export function sobratVOtvety(v: VOtvetyVhod): VOtvetyVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «v-otvety» не согласован: ${bed.join("; ")}`);
  return {
    title: "Проверка подключения",
    lead: "Только на тест-сайте. Запросы идут через настоящий API.",
    ot: { podpis: "Проверяем от имени", kompaniya: v.kompaniya },
    ostatok: {
      zagolovok: "Остаток",
      knopka: "Остаток",
      otvet: `Осталось ${v.ostatokDo} из ${v.limit} планировок`,
      svodka: "Показать сырой ответ",
      syroj: `HTTP 200\n{ "remaining": ${v.ostatokDo}, "limit": ${v.limit} }`,
    },
    zagruzka: {
      zagolovok: "Загрузить планировку",
      fajlPodpis: "Файл",
      vybrat: "Выбрать файл или фото",
      fajlVybran: `Файл выбран · ${mb(v.fajlMb)} МБ`,
      nomerPodpis: "Номер · необязательно",
      nomerPodskazka: "проверка-<время>",
      knopka: "Загрузить планировку",
      otvet: `Принято. Номер ${v.nomer}, осталось ${v.ostatokPosle}.`,
      svodka: "Показать сырой ответ",
      syroj: `HTTP 201\n{ "id": "…", "remaining": ${v.ostatokPosle} }`,
    },
    status: {
      zagolovok: "Статус",
      podpis: "Планировка",
      nomer: v.nomer,
      knopka: "Статус",
      otvet: "Готово",
      svodka: "Показать сырой ответ",
      syroj: `HTTP 200\n{ "status": "ready", "tourUrl": "https://…/tour/…" }`,
    },
    tur: { zagolovok: "Открыть тур", knopka: "Открыть тур", aktivna: true, zametka: "Откроется в новой вкладке." },
    shagi: [
      { n: 1, zagolovok: "Остаток" },
      { n: 2, zagolovok: "Загрузить планировку" },
      { n: 3, zagolovok: "Статус" },
      { n: 4, zagolovok: "Открыть тур" },
    ],
    demo: "Макет · данные условные",
    podskazka: "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).",
    podskazkaAria: "Подсказка",
  };
}

const odin = (s: string) => s.replace(/\s+/g, " ");

/** Основной текст экрана в порядке макета (без меню); переводы строк в «сыром ответе» — пробелы, как в izvlecheno.json. */
export function tekstEkrana(vid: VOtvetyVid): string[] {
  const { ostatok: o, zagruzka: z, status: s, tur: t } = vid;
  return [
    vid.title, vid.lead, vid.ot.podpis, vid.ot.kompaniya,
    o.zagolovok, o.knopka, o.otvet, o.svodka, odin(o.syroj),
    z.zagolovok, z.fajlPodpis, z.vybrat, z.fajlVybran, z.nomerPodpis, z.nomerPodskazka, z.knopka, z.otvet, z.svodka, odin(z.syroj),
    s.zagolovok, s.podpis, s.nomer, s.knopka, s.otvet, s.svodka, odin(s.syroj),
    t.zagolovok, t.knopka, t.zametka,
    vid.demo, vid.podskazka, vid.podskazkaAria,
  ];
}
