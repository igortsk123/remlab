// Z3341 (план Астры №577, тип А, M6, состояние `istoriya-spisok`): данные состояния «История» — покупки, списания, возвраты пакета планировок.
// Источники строк и чисел: `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m6, состояние istoriya-spisok) и макет `maket-vse/vozdukh/m6/maket.html`
// (константы `HROWS`, `HFLT`, `HTABLE`, `HCARDS`, `HISTORY`). Данные условные, как и в самом макете («Макет · данные условные»): ни секретов, ни настоящих
// людей, ни записей из рабочей базы; номера планов, подписи и цены — вымышленные из макета.
//
// Что здесь: ВХОД (`ISTORIYA_SPISOK_VHOD` — только факты: когда, что за движение, номер плана или размер пакета, остаток в пакете сейчас; готовых подписей
// и остатков по строкам нет), ФУНКЦИЯ `sobratIstoriyuSpisok` (чистая: тот же вход → тот же вид, без часов, случайности и сети; «Остаток» по строкам
// считается от остатка в пакете «сейчас» назад по движениям), ПРОВЕРКА СОГЛАСОВАННОСТИ входа `nesoglasovannosti`.
// Страницу и чужие фикстуры файл не трогает; в боевой код не импортируется. Состояния «istoriya-pusto», «istoriya-nenajdeno», «istoriya-oshibka» —
// отдельные состояния макета, здесь не собираются: пустой список и «показано больше, чем всего» — несогласованный вход, а не молчаливо пустой экран.
// Допущения, которых в макете нет словами (взяты из единственного примера): «Показать ещё» есть, пока показано меньше, чем всего; движение списания — ровно
// −1 планировка, возврата — +1, покупки — размер пакета; первая строка — самая новая, так что «Сейчас в пакете» = остаток после первой строки.

export type Vid = "spisanie" | "vozvrat" | "pokupka";

export type DvizhenieVhod =
  | { kogda: string; vid: "spisanie" | "vozvrat"; plan: string; sub: string }
  | { kogda: string; vid: "pokupka"; paket: number; tsenaRub: number };

export type IstoriyaVhod = {
  /** Какой фильтр по виду выбран: «Все», «Покупки», «Списания», «Возвраты». */
  filtr: "vse" | "pokupki" | "spisaniya" | "vozvraty";
  /** Движения на странице, от новых к старым (порядок как на экране). */
  dvizheniya: ReadonlyArray<DvizhenieVhod>;
  /** Сколько всего движений подходит под фильтр (число в «Показано N из M»). */
  vsego: number;
  /** Остаток планировок в пакете сейчас — стоит под списком и равен остатку после самой новой строки. */
  vPakete: number;
};

export type StrokaVida = {
  kogda: string;
  chto: string;
  sub: string;
  /** «−1», «+1», «+10»: минус — настоящий «−» (U+2212), как в макете. */
  delta: string;
  /** «Планировок» зелёным только у прихода. */
  pos: boolean;
  ostatok: string;
};

export type IstoriyaVid = {
  title: string;
  lead: string;
  excel: string;
  filtry: { knopki: ReadonlyArray<string>; aktivnaya: string; mesyac: string };
  /** Таблица — экран с шириной ПК. */
  tablica: { heads: ReadonlyArray<string>; rows: ReadonlyArray<StrokaVida> };
  /** Карточки — телефон; те же движения, в том же порядке. */
  kartochki: ReadonlyArray<{ zagolovok: string; delta: string; pos: boolean; podpis: string; ostatok: string }>;
  foot: { pokazano: string; esche: string | null };
  seichas: string;
  podskazka: string;
  demo: string;
};

const FILTRY: Record<IstoriyaVhod["filtr"], { t: string; vid: Vid | null }> = {
  vse: { t: "Все", vid: null },
  pokupki: { t: "Покупки", vid: "pokupka" },
  spisaniya: { t: "Списания", vid: "spisanie" },
  vozvraty: { t: "Возвраты", vid: "vozvrat" },
};

const MESYACY: Record<string, number> = { янв: 1, фев: 2, мар: 3, апр: 4, май: 5, июн: 6, июл: 7, авг: 8, сен: 9, окт: 10, ноя: 11, дек: 12 };

/** Минуты от начала года по подписи «30 дек, 12:20»; `null` — подпись не того вида. Год не нужен: строки одного года (ограничение фикстуры). */
export function minuty(kogda: string): number | null {
  const m = /^(\d{1,2}) ([а-я]{3}), (\d{2}):(\d{2})$/.exec(kogda);
  if (!m) return null;
  const mes = MESYACY[m[2]!];
  const den = Number(m[1]);
  const ch = Number(m[3]);
  const mi = Number(m[4]);
  if (!mes || den < 1 || den > 31 || ch > 23 || mi > 59) return null;
  return (((mes * 31 + den) * 24 + ch) * 60) + mi;
}

/** Изменение остатка одним движением: списание −1, возврат +1, покупка +размер пакета. */
export function izmenenie(d: DvizhenieVhod): number {
  return d.vid === "spisanie" ? -1 : d.vid === "vozvrat" ? 1 : d.paket;
}

/** Со знаком, как в макете: «+10», «+1», «−1» (минус — U+2212). Ноль — «0». */
export function znak(n: number): string {
  return n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : "0";
}

/** Остаток ПОСЛЕ каждой строки: от остатка «сейчас» назад — до строки i остаток был меньше на её изменение. */
export function ostatkiPoStrokam(v: IstoriyaVhod): number[] {
  const out: number[] = [];
  let tek = v.vPakete;
  for (const d of v.dvizheniya) {
    out.push(tek);
    tek -= izmenenie(d);
  }
  return out;
}

/** Вход состояния «istoriya-spisok»: числа и строки из макета M6 (все месяцы, фильтр «Все», показано 6 из 19, в пакете 7). */
export const ISTORIYA_SPISOK_VHOD: IstoriyaVhod = {
  filtr: "vse",
  dvizheniya: [
    { kogda: "30 дек, 12:20", vid: "spisanie", plan: "A-4821", sub: "Диван в гостиной" },
    { kogda: "30 дек, 11:02", vid: "spisanie", plan: "A-4817", sub: "без вашего номера" },
    { kogda: "29 дек, 18:40", vid: "spisanie", plan: "A-4809", sub: "Спальня, Анна" },
    { kogda: "27 дек, 09:40", vid: "vozvrat", plan: "A-4790", sub: "Ошибка, планировку вернули" },
    { kogda: "27 дек, 09:15", vid: "spisanie", plan: "A-4790", sub: "Кухня 12 м²" },
    { kogda: "22 дек, 09:15", vid: "pokupka", paket: 10, tsenaRub: 120 },
  ],
  vsego: 19,
  vPakete: 7,
};

/** Что не сходится во входе; пусто — вход согласован. Каждая строка называет, что именно и какие числа. */
export function nesoglasovannosti(v: IstoriyaVhod): string[] {
  const bed: string[] = [];
  if (!(v.filtr in FILTRY)) bed.push(`фильтр «${String(v.filtr)}» неизвестен`);
  if (!Number.isInteger(v.vsego) || v.vsego < 0) bed.push(`всего движений: ${v.vsego} — должно быть целое не меньше нуля`);
  if (!Number.isInteger(v.vPakete) || v.vPakete < 0) bed.push(`остаток в пакете: ${v.vPakete} — должен быть целым не меньше нуля`);
  if (v.dvizheniya.length === 0) bed.push("движений нет — это состояние «istoriya-pusto», здесь оно не собирается");
  if (v.dvizheniya.length > v.vsego) bed.push(`показано ${v.dvizheniya.length}, а всего ${v.vsego}`);
  const kakoj = FILTRY[v.filtr]?.vid ?? null;
  const videli = new Set<string>();
  let pered: number | null = null;
  for (const d of v.dvizheniya) {
    const m = minuty(d.kogda);
    if (m === null) bed.push(`время «${d.kogda}» не в виде «30 дек, 12:20»`);
    else if (pered !== null && m > pered) bed.push(`«${d.kogda}» новее предыдущей строки — список должен идти от новых к старым`);
    if (m !== null) pered = m;
    if (kakoj && d.vid !== kakoj) bed.push(`в фильтре «${FILTRY[v.filtr].t}» есть движение другого вида: «${d.kogda}»`);
    if (d.vid === "pokupka") {
      if (!Number.isInteger(d.paket) || d.paket < 1) bed.push(`размер пакета в покупке «${d.kogda}»: ${d.paket} — должен быть целым не меньше 1`);
      if (!Number.isFinite(d.tsenaRub) || d.tsenaRub <= 0) bed.push(`цена в покупке «${d.kogda}»: ${d.tsenaRub} — должна быть больше нуля`);
    } else {
      if (!/^A-\d+$/.test(d.plan)) bed.push(`номер плана «${d.plan}» не в виде «A-4821»`);
      if (!d.sub.trim()) bed.push(`у движения «${d.kogda}» нет подписи`);
      // Одно и то же списание или возврат по одному плану в одну минуту дважды — задвоение строки.
      const klyuch = `${d.vid}|${d.plan}|${d.kogda}`;
      if (videli.has(klyuch)) bed.push(`движение «${d.kogda}» по плану ${d.plan} повторяется`);
      videli.add(klyuch);
    }
  }
  // Остаток не уходит ниже нуля ни после одной строки и до самой старой показанной (считается назад от остатка «сейчас»).
  const ost = ostatkiPoStrokam(v);
  ost.forEach((o, i) => {
    if (o < 0) bed.push(`остаток после строки «${v.dvizheniya[i]!.kogda}» получается ${o} — меньше нуля`);
  });
  const posled = v.dvizheniya[v.dvizheniya.length - 1];
  if (posled && ost.length) {
    const do_ = ost[ost.length - 1]! - izmenenie(posled);
    if (do_ < 0) bed.push(`до самой старой показанной строки «${posled.kogda}» остаток получается ${do_} — меньше нуля`);
  }
  return bed;
}

/** Собирает вид состояния из входа. Чистая функция; несогласованный вход — ошибка со списком причин, а не молчаливо неверный экран. */
export function sobratIstoriyuSpisok(v: IstoriyaVhod): IstoriyaVid {
  const bed = nesoglasovannosti(v);
  if (bed.length) throw new Error(`вход «istoriya-spisok» не согласован: ${bed.join("; ")}`);
  const ost = ostatkiPoStrokam(v);
  const stroki: StrokaVida[] = v.dvizheniya.map((d, i) => {
    const dl = izmenenie(d);
    return {
      kogda: d.kogda,
      chto: d.vid === "pokupka" ? `Покупка · пакет ${d.paket}` : `${d.vid === "spisanie" ? "Списание" : "Возврат"} · план ${d.plan}`,
      sub: d.vid === "pokupka" ? `оплачен, ${d.tsenaRub} ₽/шт.` : d.sub,
      delta: znak(dl),
      pos: dl > 0,
      ostatok: String(ost[i]),
    };
  });
  return {
    title: "История",
    lead: "Покупки, списания, возвраты",
    excel: "Скачать в Excel",
    filtry: { knopki: Object.values(FILTRY).map((f) => f.t), aktivnaya: FILTRY[v.filtr].t, mesyac: "Все месяцы" },
    tablica: { heads: ["Когда (МСК)", "Что", "Планировок", "Остаток"], rows: stroki },
    kartochki: stroki.map((s) => ({ zagolovok: s.chto, delta: s.delta, pos: s.pos, podpis: `${s.sub} · ${s.kogda}`, ostatok: `ост. ${s.ostatok}` })),
    foot: { pokazano: `Показано ${v.dvizheniya.length} из ${v.vsego}`, esche: v.dvizheniya.length < v.vsego ? "Показать ещё" : null },
    seichas: `Сейчас в пакете: ${v.vPakete}`,
    podskazka: "Остаток считается после каждой строки. Сверьте с вашей выгрузкой — должно сходиться.",
    demo: "Макет · данные условные",
  };
}

/**
 * Основной текст экрана в порядке чтения — как его выбирает `izvlecheno.json` (без пунктов бокового меню, без чисел в ячейках «Планировок» и «Остаток»
 * и без подписей-подсказок): так вид сверяется с извлечением из макета строка в строку. Карточки телефона — те же движения, в извлечение не входят.
 */
export function tekstEkrana(vid: IstoriyaVid): string[] {
  const out: string[] = [vid.title, vid.lead, vid.excel, ...vid.filtry.knopki, vid.filtry.mesyac, ...vid.tablica.heads];
  for (const r of vid.tablica.rows) out.push(r.kogda, r.chto, r.sub);
  out.push(vid.foot.pokazano, ...(vid.foot.esche ? [vid.foot.esche] : []), vid.seichas, vid.demo);
  return out;
}
