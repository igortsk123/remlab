// Данные состояния «p-stop» экрана M7 «Подписка» (Z3129, план Астры № 625, тип А): компания остановлена — оформить подписку нельзя,
// а счета прежних месяцев остаются видны со скачиванием PDF. Строки — из `maket-vse/sverka-en-dannye/izvlecheno.json` (m7 / p-stop)
// и макета `vozdukh/m7` (P_STOP, P_INV, INV). Только данные и чистые функции: ни страницы, ни сети, ни чтения файлов.
// Данные условные: код партнёра и счета — из макета, настоящих людей и секретов нет.

export type StatusScheta = "oplachen" | "zhdem";

export type Schet = {
  nomer: number;
  /** День и месяц (1–12) выставления: год в макете не показан. */
  den: number;
  mesyac: number;
  shtuk: number;
  summaRub: number;
  /** Аванс по счёту, ₽; `null` — без аванса. */
  avansRub: number | null;
  status: StatusScheta;
};

export type PStopVhod = {
  /** Компания остановлена. Если `false`, это не «p-stop», а «p-net»/«p-forma»/«p-est». */
  ostanovlena: boolean;
  kodPartnera: string;
  scheta: Schet[];
};

export type StrokaScheta = {
  schet: string;
  paket: string;
  pometka: string | null;
  status: { t: string; c: "ok" | "gr" };
  pdf: string;
};

export type PStopVid = {
  title: string;
  lead: string;
  predupr: { rol: "alert"; c: "wa"; t: string };
  scheta: {
    zagolovok: string;
    kodPodpis: string;
    kod: string;
    golovki: [string, string, string];
    stroki: StrokaScheta[];
    podskazka: string;
    podskazkaAria: string;
  };
  demo: string;
};

/** Короткие названия месяцев так, как они записаны в макете: «15 дек.», «15 нояб.», «15 янв.». В макете встречены только эти три. */
const MESYAC_MAKETA: Record<number, string> = { 1: "янв.", 11: "нояб.", 12: "дек." };

/** Число с пробелом тысяч: 30000 → «30 000». */
export function gruppa(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

/** Вход, как в макете: три счёта в порядке макета (№ 27, № 26, № 28). */
export const PSTOP_VHOD: PStopVhod = {
  ostanovlena: true,
  kodPartnera: "RL-4F7K2",
  scheta: [
    { nomer: 27, den: 15, mesyac: 12, shtuk: 200, summaRub: 30000, avansRub: null, status: "oplachen" },
    { nomer: 26, den: 15, mesyac: 11, shtuk: 200, summaRub: 30000, avansRub: 4000, status: "oplachen" },
    { nomer: 28, den: 15, mesyac: 1, shtuk: 150, summaRub: 24000, avansRub: null, status: "zhdem" },
  ],
};

const DNI_V_MESYACE = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const natural = (n: number) => Number.isInteger(n) && n >= 1;

/** Причины, по которым вход нельзя превратить в экран «p-stop». Пусто — вход годен. */
export function nesoglasovannosti(v: PStopVhod): string[] {
  const bed: string[] = [];
  if (!v.ostanovlena) bed.push("компания не остановлена — это не состояние «p-stop»");
  if (!/^RL-[A-Z0-9]{5}$/.test(v.kodPartnera)) bed.push(`код партнёра «${v.kodPartnera}» — не вида RL-XXXXX`);
  if (v.scheta.length === 0) bed.push("счетов нет — в «p-stop» макет показывает счета");
  const nomera = new Set<number>();
  for (const s of v.scheta) {
    if (!natural(s.nomer)) bed.push(`номер счёта ${s.nomer} — целое не меньше 1`);
    if (nomera.has(s.nomer)) bed.push(`номер счёта ${s.nomer} повторяется`);
    nomera.add(s.nomer);
    if (!natural(s.mesyac) || s.mesyac > 12) bed.push(`у счёта № ${s.nomer} месяц ${s.mesyac} — от 1 до 12`);
    else if (!natural(s.den) || s.den > DNI_V_MESYACE[s.mesyac - 1]!) bed.push(`у счёта № ${s.nomer} день ${s.den} в месяце ${s.mesyac} не бывает`);
    if (!natural(s.shtuk)) bed.push(`у счёта № ${s.nomer} планировок ${s.shtuk} — целое не меньше 1`);
    if (!natural(s.summaRub)) bed.push(`у счёта № ${s.nomer} сумма ${s.summaRub} — целое не меньше 1`);
    if (s.avansRub !== null && (!natural(s.avansRub) || s.avansRub >= s.summaRub)) bed.push(`у счёта № ${s.nomer} аванс ${s.avansRub} должен быть целым и меньше суммы ${s.summaRub}`);
    if (s.status !== "oplachen" && s.status !== "zhdem") bed.push(`у счёта № ${s.nomer} неизвестный статус «${String(s.status)}»`);
    if (natural(s.mesyac) && s.mesyac <= 12 && MESYAC_MAKETA[s.mesyac] === undefined) bed.push(`у счёта № ${s.nomer} месяц ${s.mesyac}: подпись в макете есть только для января, ноября и декабря`);
  }
  return bed;
}

/** Известные расхождения макета: не мешают собрать вид, названы, чтобы их не потерять. */
export function rashozhdeniyaMaketa(v: PStopVhod): string[] {
  const r: string[] = [];
  const n = v.scheta.map((s) => s.nomer);
  const ubyv = n.every((x, i) => i === 0 || x < n[i - 1]!);
  const vozr = n.every((x, i) => i === 0 || x > n[i - 1]!);
  if (!ubyv && !vozr) r.push(`счета идут в порядке ${n.map((x) => `№ ${x}`).join(", ")} — не по номеру ни вверх, ни вниз`);
  r.push("«Скачать PDF» в макете — span, а не ссылка или кнопка");
  return r;
}

/** Вид экрана. Несогласованный вход отклоняется. */
export function sobratPStop(v: PStopVhod): PStopVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «p-stop» не согласован: ${bed.join("; ")}`);
  return {
    title: "Подписка",
    lead: "Счёт каждый месяц — без повторного оформления.",
    predupr: { rol: "alert", c: "wa", t: "Компания остановлена — оформить подписку нельзя." },
    scheta: {
      zagolovok: "Счета подписки",
      kodPodpis: "Код партнёра",
      kod: v.kodPartnera,
      golovki: ["Счёт", "Пакет", "Статус"],
      stroki: v.scheta.map((s) => ({
        schet: `№ ${s.nomer} от ${s.den} ${MESYAC_MAKETA[s.mesyac]}`,
        paket: `${s.shtuk} шт. · ${gruppa(s.summaRub)} ₽`,
        pometka: s.avansRub === null ? null : `с авансом ${gruppa(s.avansRub)} ₽`,
        status: s.status === "oplachen" ? { t: "Оплачен", c: "ok" } : { t: "Ждём оплату", c: "gr" },
        pdf: "Скачать PDF",
      })),
      podskazka: "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
      podskazkaAria: "Подсказка",
    },
    demo: "Макет · данные условные",
  };
}

/** Основной текст экрана в порядке макета (без меню). */
export function tekstEkrana(vid: PStopVid): string[] {
  const s = vid.scheta;
  return [
    vid.title, vid.lead, vid.predupr.t, s.zagolovok, s.kodPodpis, s.kod, ...s.golovki,
    ...s.stroki.flatMap((r) => [r.schet, r.paket, ...(r.pometka ? [r.pometka] : []), r.status.t, r.pdf]),
    vid.demo, s.podskazka, s.podskazkaAria,
  ];
}
