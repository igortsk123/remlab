// Данные состояния M6 «limit-konec» (Z3333, задача плана Астры №565, тип А): «Кабинет партнёра → Лимит», пакет закончился — осталось 0 из 10.
// Что видно по макету vozdukh/m6 (данные — maket-vse/sverka-en-dannye/izvlecheno.json, ключ m6, состояние limit-konec; в макете это LIMIT({rest:0, bar:"e", banner:"e", schet:true, packs:"used"})):
// заголовок «Лимит» с подписью «Сколько планировок осталось» и кнопкой «Пополнить»; красная плашка (role=alert) «Пакет закончился» с кнопкой «Пополнить»; карточка «Пакет «Платный»» с цифрой 0,
// красной полосой и строкой «потрачено 10 · выдан 22 дек · использован»; строка про выставленный счёт № 17 со ссылкой «Скачать счёт»; «Цвет полосы», «14 дней · всего 9», «Пакеты по очереди»
// (оба использованы), «Цены за планировку». На телефоне внизу ещё одна «Пополнить».
// Чистая функция: из известных входных считает вид. Ничего не пишет, в сеть и в базу не ходит; компаний, людей и счетов настоящих нет (счёт № 17 и цены — условные, как и весь макет).
// Числа и слова считает тот же код, что и страница (`lib/lk/limit-view.ts`): остаток и «потрачено», «планировок», дата «22 дек», сумма дней, порог «Мало».
// Пробелы в числах и словах записаны обычными (как в выгрузке макета); страница ставит неразрывные (U+00A0) — на вид то же.
// Тексты макета записаны здесь — страница обязана с ними совпасть (задача Б к №565); где сегодня говорит иначе, перечислено в тесте (блок «что сегодня расходится»).

import { barHeights, legendLow, limitNumbers, lowAtOf, plan, shortDate, stateOf, total14, type LimitState } from "@/lib/lk/limit-view";
import { num } from "@/lib/admin/partners-view";

export const STATE_ID = "limit-konec";
export const SCREEN_ID = "m6";

/** Тексты по макету (RU). Менять только вместе с макетом. */
export const MAKET = {
  menuCurrent: "Лимит",
  title: "Лимит",
  lead: "Сколько планировок осталось",
  topup: "Пополнить",
  bannerTitle: "Пакет закончился",
  bannerText: "Новые планировки не принимаются, принятые обрабатываются.",
  packTitle: "Пакет «Платный»",
  packTip: "Письмо придёт, когда остатка хватит меньше чем на 14 дней.",
  ofLabel: "осталось из",
  invoiceLink: "Скачать счёт",
  legendTitle: "Цвет полосы",
  legendTip: "Когда пакет закончится, покупатель на вашем сайте увидит: «3D-тур сейчас недоступен. Попробуйте позже.»",
  legendNorm: { title: "Норма", text: "расходуется спокойно" },
  legendLowTitle: "Мало",
  legendOut: { title: "Закончился", text: "новые не принимаются" },
  daysTip: "Сколько планировок вы отправляли в день.",
  daysAria: "Планировок по дням",
  packsTitle: "Пакеты по очереди",
  packsTip: "Списание — с пакета, который сгорает раньше. Срок — 12 месяцев с зачисления.",
  used: "использован",
  pricesTitle: "Цены за планировку",
  pricesTip: "Цена фиксируется на весь пакет. Выберите объём — выставим счёт.",
  pricesLead: "Чем больше пакет — тем дешевле",
  perPiece: "/шт.",
  tipAria: "Подсказка",
  note: "Макет · данные условные",
} as const;

export type FixtureInput = {
  /** Пакет: сколько выдано и сколько осталось. */
  size: number;
  remaining: number;
  /** Размер последнего пополнения: от него считается порог «Мало». */
  lastTopup: number;
  /** Когда выдан последний пакет (ISO). */
  issuedAt: string;
  /** Последние 14 дней подряд, от старого к сегодняшнему: дата «ГГГГ-ММ-ДД» и сколько планировок. */
  days: { day: string; n: number }[];
  /** Выставленный и ещё не оплаченный счёт; нет — null. */
  request: { nomer: string; qty: number; sum: number } | null;
  /** Пакеты по очереди: размер, цена за штуку, когда выдан, сколько осталось. */
  packages: { qty: number; price: number; at: string; left: number }[];
  /** Договора нет — «Пополнить» неактивна. В этом состоянии — false. */
  needContract: boolean;
  /** Цены по ступеням для плашек «Цены за планировку» — по макету (условные). */
  tiers: { range: string; price: number }[];
};

/** Известные входные: пакет 10 из 10 израсходован, счёт № 17 ждёт оплату, оба пакета использованы. Условные данные, как и весь макет. */
export const KNOWN_INPUT: FixtureInput = {
  size: 10,
  remaining: 0,
  lastTopup: 10,
  issuedAt: "2026-12-22T09:15:00Z",
  days: [0, 1, 2, 1, 0, 1, 0, 0, 0, 0, 1, 0, 1, 2].map((n, i) => ({ day: `2026-12-${String(17 + i).padStart(2, "0")}`, n })),
  request: { nomer: "17", qty: 50, sum: 5000 },
  packages: [
    { qty: 10, price: 120, at: "2026-12-12T09:15:00Z", left: 0 },
    { qty: 10, price: 120, at: "2026-12-22T09:15:00Z", left: 0 },
  ],
  needContract: false,
  tiers: [
    { range: "1–9 шт.", price: 150 },
    { range: "10–49 шт.", price: 120 },
    { range: "50–199 шт.", price: 100 },
    { range: "200–499 шт.", price: 85 },
    { range: "500–999 шт.", price: 70 },
    { range: "от 1 000 шт.", price: 55 },
  ],
};

/** Неразрывные пробелы страницы — в обычные, как в выгрузке макета. */
const sp = (s: string): string => s.replace(/\u00a0/g, " ");

export type LimitKonecView = {
  state: "limit-konec";
  menuCurrent: string;
  title: string;
  lead: string;
  /** Кнопки «Пополнить»: в шапке (на ПК), в плашке и внизу (на телефоне). */
  topup: { header: { label: string; kind: "secondary"; disabled: boolean }; banner: { label: string; kind: "primary"; disabled: boolean }; mobile: { label: string; kind: "secondary"; disabled: boolean } };
  banner: { role: "alert"; title: string; text: string };
  pack: { title: string; tip: string; big: string; of: string; bar: { state: LimitState; percent: number }; spent: string };
  invoice: { text: string; link: string } | null;
  legend: { title: string; tip: string; rows: { title: string; text: string }[] };
  days: { title: string; tip: string; aria: string; bars: { n: number; label: string; share: number }[]; first: string; today: string };
  packs: { title: string; tip: string; rows: { text: string; status: string }[] };
  prices: { title: string; tip: string; lead: string; tiers: { range: string; price: string }[] };
  tipAria: string;
  note: string;
};

/** Из известных входных — вид экрана «Лимит» в состоянии «пакет закончился»; одни и те же входные дают один и тот же вид. */
export function buildView(input: FixtureInput): LimitKonecView {
  const i = input;
  const n = limitNumbers(i.remaining, i.size);
  const shares = barHeights(i.days);
  const lowAt = lowAtOf(i.lastTopup);
  const off = i.needContract;
  return {
    state: STATE_ID,
    menuCurrent: MAKET.menuCurrent,
    title: MAKET.title,
    lead: MAKET.lead,
    topup: {
      header: { label: MAKET.topup, kind: "secondary", disabled: off },
      banner: { label: MAKET.topup, kind: "primary", disabled: off },
      mobile: { label: MAKET.topup, kind: "secondary", disabled: off },
    },
    banner: { role: "alert", title: MAKET.bannerTitle, text: MAKET.bannerText },
    pack: {
      title: MAKET.packTitle,
      tip: MAKET.packTip,
      big: num(n.big),
      of: `${MAKET.ofLabel} ${num(n.of)}`,
      bar: { state: stateOf(i.remaining, i.lastTopup), percent: n.barPercent },
      spent: `потрачено ${num(n.spent)} · выдан ${shortDate(i.issuedAt)}${i.remaining <= 0 ? ` · ${MAKET.used}` : ""}`,
    },
    invoice: i.request ? { text: sp(`Счёт № ${i.request.nomer} · ${plan(i.request.qty)} · ${num(i.request.sum)} ₽ — ждём оплату`), link: MAKET.invoiceLink } : null,
    legend: {
      title: MAKET.legendTitle,
      tip: MAKET.legendTip,
      rows: [
        { title: MAKET.legendNorm.title, text: MAKET.legendNorm.text },
        { title: MAKET.legendLowTitle, text: sp(legendLow(lowAt)) },
        { title: MAKET.legendOut.title, text: MAKET.legendOut.text },
      ],
    },
    days: {
      title: `14 дней · всего ${num(total14(i.days))}`,
      tip: MAKET.daysTip,
      aria: MAKET.daysAria,
      bars: i.days.map((d, k) => ({ n: d.n, label: d.n > 0 ? String(d.n) : "", share: shares[k]! })),
      first: shortDate(`${i.days[0]!.day}T12:00:00Z`),
      today: `Сегодня · ${num(i.days[i.days.length - 1]!.n)}`,
    },
    packs: {
      title: MAKET.packsTitle,
      tip: MAKET.packsTip,
      rows: i.packages.map((p) => ({
        text: sp(`${plan(p.qty)} · оплачен · ${p.price} ₽/шт. · ${shortDate(p.at)}`),
        status: p.left === 0 ? MAKET.used : `осталось ${num(p.left)}`,
      })),
    },
    prices: { title: MAKET.pricesTitle, tip: MAKET.pricesTip, lead: MAKET.pricesLead, tiers: i.tiers.map((t) => ({ range: t.range, price: `${t.price} ₽${MAKET.perPiece}` })) },
    tipAria: MAKET.tipAria,
    note: MAKET.note,
  };
}
