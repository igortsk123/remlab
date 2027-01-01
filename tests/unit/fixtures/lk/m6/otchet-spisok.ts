// Данные состояния «otchet-spisok» экрана M6 «Отчёт для акта» кабинета партнёра (Z3357, план Астры № 601, тип А): за выбранный период
// есть списания — итоговая строка, список офисов с их числами и блок «Покупатели за 14 дней» с числами и столбиками по дням.
// Строки — из `maket-vse/sverka-en-dannye/izvlecheno.json` (m6 / otchet-spisok) и макета `vozdukh/m6` (OHD, OPER, ORES, OVIS, DAYSV).
// Только данные и чистые функции: ни страницы, ни сети, ни чтения файлов. Данные условные: как в макете.

export type Den = { god: number; mes: number; den: number };

export type Ofis = {
  /** Название офиса; null — «Без офиса» (списания без офиса идут последней строкой). */
  imya: string | null;
  /** Через что пришли списания: «Сайт, основной», «Загрузка из кабинета». */
  kanal: string;
  planirovok: number;
  prodlenij: number;
};

export type OtchetVhod = {
  period: { s: Den; po: Den };
  /** Сегодня (по Москве): конец окна «за 14 дней». */
  segodnya: Den;
  ofisy: Ofis[];
  vizity: { povtornyh: number; perehodov: number; poDnyam: number[] };
  /** С какого дня считаем визиты (в окне 14 дней); раньше сбор не включали, там нули. */
  sborSDnya: Den;
};

export type OtchetVid = {
  zagolovok: string;
  podzagolovok: string;
  period: { podpis: string; podskazka: string; s: { podpis: string; znachenie: string }; po: { podpis: string; znachenie: string }; knopka: string };
  itog: { diapazon: string; svodka: string; skachat: string };
  ofisy: { nazvanie: string; kanal: string; planirovok: string; prodlenij: string | null; planirovokChislo: number; prodlenijChislo: number }[];
  pokupateli: {
    zagolovok: string;
    podskazka: string;
    chisla: { znachenie: number; podpis: string }[];
    dni: { podpis: string; stolbiki: { n: number; podpis: string; vysota: number }[]; os: { nachalo: string; konec: string } };
    sbor: { tekst: string; podskazka: string };
  };
  demo: string;
  podskazkaAria: string;
};

export const OTCHET_VHOD: OtchetVhod = {
  period: { s: { god: 2026, mes: 12, den: 1 }, po: { god: 2026, mes: 12, den: 30 } },
  segodnya: { god: 2026, mes: 12, den: 30 },
  ofisy: [
    { imya: "Центр", kanal: "Сайт, основной", planirovok: 11, prodlenij: 2 },
    { imya: "Север", kanal: "Сайт, основной", planirovok: 5, prodlenij: 0 },
    { imya: null, kanal: "Загрузка из кабинета", planirovok: 2, prodlenij: 0 },
  ],
  vizity: { povtornyh: 36, perehodov: 24, poDnyam: [0, 0, 0, 3, 5, 8, 7, 4, 3, 6, 9, 7, 4, 6] },
  sborSDnya: { god: 2026, mes: 12, den: 20 },
};

export const DNEJ_V_OKNE = 14;
/** Период отчёта — не больше года: разница между «По» и «С» не больше этого числа дней (макет otchet-daty: «период — до года»). */
export const MAKS_PERIOD_DNEJ = 365;
/** Высота столбика в пикселях: нулевой день — 2, иначе пропорция от самого высокого дня, но не ниже 16, верх 80 (как в макете). */
export const STOLBIK = { nol: 2, min: 16, max: 80 } as const;

const KOROTKO = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"] as const;
const RODITELNYJ = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"] as const;
const dve = (n: number) => String(n).padStart(2, "0");
const utc = (d: Den) => Date.UTC(d.god, d.mes - 1, d.den);
const SUTKI = 86_400_000;

/** «01.12.2026». */
export function dataPolnaya(d: Den): string {
  return `${dve(d.den)}.${dve(d.mes)}.${d.god}`;
}

/** «17 дек». */
export function dataKratko(d: Den): string {
  return `${d.den} ${KOROTKO[d.mes - 1]}`;
}

/** Дата на n дней раньше (n может быть 0). */
export function dnejRanshe(d: Den, n: number): Den {
  const x = new Date(utc(d) - n * SUTKI);
  return { god: x.getUTCFullYear(), mes: x.getUTCMonth() + 1, den: x.getUTCDate() };
}

/** Сколько суток от a до b (b позже — положительное). */
export function razmerDnej(a: Den, b: Den): number {
  return Math.round((utc(b) - utc(a)) / SUTKI);
}

function dataSushchestvuet(d: Den): boolean {
  if (![d.god, d.mes, d.den].every(Number.isInteger)) return false;
  if (d.mes < 1 || d.mes > 12 || d.den < 1) return false;
  return d.den <= new Date(Date.UTC(d.god, d.mes, 0)).getUTCDate();
}

const neotricatelnoeCeloe = (n: number) => Number.isInteger(n) && n >= 0;

/** Причины, по которым вход нельзя превратить в экран «есть списания». Пусто — вход годен. */
export function nesoglasovannosti(v: OtchetVhod): string[] {
  const bed: string[] = [];
  const daty = { "С": v.period.s, "По": v.period.po, "сегодня": v.segodnya, "начало сбора визитов": v.sborSDnya };
  let vseDaty = true;
  for (const [imya, d] of Object.entries(daty)) {
    if (!dataSushchestvuet(d)) {
      bed.push(`дата «${imya}» не существует`);
      vseDaty = false;
    }
  }
  if (vseDaty) {
    const dlina = razmerDnej(v.period.s, v.period.po);
    if (dlina < 0) bed.push("«С» позже «По»");
    else if (dlina > MAKS_PERIOD_DNEJ) bed.push(`период ${dlina} дн. — больше года (${MAKS_PERIOD_DNEJ})`);
    if (razmerDnej(v.period.po, v.segodnya) < 0) bed.push("«По» в будущем");
    const otNachala = razmerDnej(v.sborSDnya, v.segodnya);
    if (otNachala < 0 || otNachala > DNEJ_V_OKNE - 1) bed.push("сбор визитов начат вне окна 14 дней — подпись «Считаем с …» для такого окна не показывается");
  }
  if (v.ofisy.length < 1) bed.push("офисов нет — это состояние «за период планировок нет»");
  const imena = v.ofisy.filter((o) => o.imya !== null).map((o) => (o.imya as string).trim());
  v.ofisy.forEach((o, i) => {
    if (o.imya !== null && o.imya.trim() === "") bed.push(`офис ${i + 1}: название пустое`);
    if (o.kanal.trim() === "") bed.push(`офис ${i + 1}: канал пустой`);
    if (!neotricatelnoeCeloe(o.planirovok) || !neotricatelnoeCeloe(o.prodlenij)) bed.push(`офис ${i + 1}: числа — целые не меньше 0`);
    else if (o.planirovok + o.prodlenij < 1) bed.push(`офис ${i + 1}: списаний нет — в список не попадает`);
    if (o.imya === null && i !== v.ofisy.length - 1) bed.push("«Без офиса» — только последней строкой");
  });
  if (v.ofisy.filter((o) => o.imya === null).length > 1) bed.push("«Без офиса» — одна строка");
  if (new Set(imena).size !== imena.length) bed.push("названия офисов повторяются");
  const dni = v.vizity.poDnyam;
  if (dni.length !== DNEJ_V_OKNE) bed.push(`дней ${dni.length} — должно быть ${DNEJ_V_OKNE}`);
  else if (!dni.every(neotricatelnoeCeloe)) bed.push("визиты по дням — целые не меньше 0");
  else {
    const summa = dni.reduce((a, b) => a + b, 0);
    if (summa < 1) bed.push("визитов нет — это состояние «визитов пока нет»");
    if (!neotricatelnoeCeloe(v.vizity.povtornyh) || v.vizity.povtornyh > summa) bed.push(`повторных ${v.vizity.povtornyh} — целое от 0 до числа визитов (${summa})`);
    if (!neotricatelnoeCeloe(v.vizity.perehodov) || v.vizity.perehodov > summa) bed.push(`переходов в магазин ${v.vizity.perehodov} — целое от 0 до числа визитов (${summa})`);
    if (vseDaty) {
      const nol = razmerDnej(v.sborSDnya, v.segodnya);
      const pervyj = DNEJ_V_OKNE - 1 - nol;    // номер дня окна, с которого считаем
      if (nol >= 0 && nol <= DNEJ_V_OKNE - 1 && dni.slice(0, pervyj).some((n) => n !== 0)) bed.push("до начала сбора визитов в днях должны быть нули");
    }
  }
  return bed;
}

/** Известные расхождения макета: не мешают собрать вид, названы, чтобы их не потерять. */
export function rashozhdeniyaMaketa(): string[] {
  return [
    "в izvlecheno.json нет чисел и дат (11, 2, 62, 36, 24, 01.12.2026, 30.12.2026): сверка по тексту их не видит, числа проверяются по виду",
    "«С», «По», «Показать», «Скачать для акта» и вопросики «?» в макете — span и label без поля ввода, а не input и button",
    "подпись «17 дек» на оси дней в макете записана текстом и совпадает с «сегодня минус 13 дней» только случайно; здесь она считается",
    "подпись «Считаем с 20 декабря» в макете стоит всегда; здесь показывается, только когда начало сбора внутри окна 14 дней",
  ];
}

/** Вид экрана. Несогласованный вход отклоняется. */
export function sobratOtchet(v: OtchetVhod): OtchetVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «otchet-spisok» не согласован: ${bed.join("; ")}`);
  const dni = v.vizity.poDnyam;
  const summa = dni.reduce((a, b) => a + b, 0);
  const vysokij = Math.max(...dni, 1);
  const planirovok = v.ofisy.reduce((a, o) => a + o.planirovok, 0);
  const prodlenij = v.ofisy.reduce((a, o) => a + o.prodlenij, 0);
  const pervyjDen = dnejRanshe(v.segodnya, DNEJ_V_OKNE - 1);
  return {
    zagolovok: "Отчёт для акта",
    podzagolovok: "Списания по офисам — для сверки",
    period: {
      podpis: "Сколько списано из пакета за период",
      podskazka: "Готовые планировки и продления тура — каждое считается за одну. Сутки — по Москве.",
      s: { podpis: "С", znachenie: dataPolnaya(v.period.s) },
      po: { podpis: "По", znachenie: dataPolnaya(v.period.po) },
      knopka: "Показать",
    },
    itog: {
      diapazon: `${dataPolnaya(v.period.s)} — ${dataPolnaya(v.period.po)}`,
      svodka: `Планировок ${planirovok} · продлений ${prodlenij} · списано ${planirovok + prodlenij}`,
      skachat: "Скачать для акта",
    },
    ofisy: v.ofisy.map((o) => ({
      nazvanie: o.imya === null ? "Без офиса" : `Офис «${o.imya}»`,
      kanal: `через «${o.kanal}»`,
      planirovok: "Планировок",
      prodlenij: o.prodlenij > 0 ? "· продлений" : null,
      planirovokChislo: o.planirovok,
      prodlenijChislo: o.prodlenij,
    })),
    pokupateli: {
      zagolovok: "Покупатели за 14 дней",
      podskazka: "Сколько раз открывали ваши ссылки с 3D-туром.",
      chisla: [
        { znachenie: summa, podpis: "визита" },
        { znachenie: v.vizity.povtornyh, podpis: "повторных" },
        { znachenie: v.vizity.perehodov, podpis: "перехода в магазин" },
      ],
      dni: {
        podpis: "Планировок по дням",
        stolbiki: dni.map((n) => ({
          n,
          podpis: n > 0 ? String(n) : "",
          vysota: n > 0 ? Math.max(STOLBIK.min, (n / vysokij) * STOLBIK.max) : STOLBIK.nol,
        })),
        os: { nachalo: dataKratko(pervyjDen), konec: `Сегодня · ${dni[dni.length - 1]}` },
      },
      sbor: { tekst: `Считаем с ${v.sborSDnya.den} ${RODITELNYJ[v.sborSDnya.mes - 1]}`, podskazka: "Раньше сбор визитов не включали." },
    },
    demo: "Макет · данные условные",
    podskazkaAria: "Подсказка",
  };
}

/**
 * Основной текст экрана в порядке izvlecheno.json (без меню). Чисел и дат там нет (см. `rashozhdeniyaMaketa`), поэтому здесь их тоже нет:
 * «Планировок 18 · продлений 2 · списано 20» — одна строка с числами, она в izvlecheno.json есть, и она здесь.
 */
export function tekstEkrana(vid: OtchetVid): string[] {
  const p = vid.period;
  const k = vid.pokupateli;
  return [
    vid.zagolovok, vid.podzagolovok, p.podpis, p.s.podpis, p.po.podpis, p.knopka,
    vid.itog.svodka, vid.itog.skachat,
    ...vid.ofisy.flatMap((o) => [o.nazvanie, o.kanal, o.planirovok, ...(o.prodlenij ? [o.prodlenij] : [])]),
    k.zagolovok, ...k.chisla.map((c) => c.podpis), k.dni.os.nachalo, k.dni.os.konec, k.sbor.tekst,
    vid.demo,
    p.podskazka, vid.podskazkaAria, k.podskazka, vid.podskazkaAria, k.dni.podpis, k.sbor.podskazka, vid.podskazkaAria,
  ];
}
