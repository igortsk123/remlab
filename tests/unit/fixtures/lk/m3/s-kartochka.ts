// Данные состояния «Карточка ссылки» (s-kartochka) раздела «Ссылки покупателей» в «Админ» (M3; план Астры №511, тип А). Чистая функция: из входных данных ссылки и её визитов
// собирает вид карточки (шапка, плашка, блок «Ссылка», кнопки, блок «Визиты»). Без обращений к сети, базе, времени и часовому поясу: один и тот же вход всегда даёт один и тот же вид.
// Источник строк — maket-vse/vozdukh/m3 (состояние s-kartochka) и maket-vse/sverka-en-dannye/izvlecheno.json (ключ m3, s-kartochka); всё условное («Макет · данные условные»):
// настоящих людей, телефонов, ключей и секретов здесь нет, имя менеджера и адреса — те условные, что в макете. Страницу и чужие фикстуры файл не трогает.
// Чего нет в izvlecheno.json (там нет слов): время событий и «№ 10588 → № 20611» у «Заменил» — взяты из maket.html. Правила, которых нет в макете (минуты ровно, часы), описаны у функции.

export const M3_BACK = "‹ Ссылки покупателей";
export const M3_DEMO = "Макет · данные условные";
export const M3_VISITS_BADGE = "подробно — только владельцу";
export const M3_BUTTONS = ["Открыть загрузку", "Открыть тур"] as const;

/** Статус ссылки (плашка справа в шапке). В макете s-kartochka один — «опубликована» (pill ok). */
export type M3LinkStatus = "published";
export const M3_LINK_STATUS: Record<M3LinkStatus, { label: string; tone: "success" }> = { published: { label: "опубликована", tone: "success" } };

/** С чего зашёл покупатель: подпись в заголовке визита («телефон», «ПК»). */
export type M3Device = "phone" | "pc";
export const M3_DEVICE: Record<M3Device, string> = { phone: "телефон", pc: "ПК" };

/** Что делал покупатель: подпись события в визите. */
export type M3EventKind = "room" | "walk" | "photo" | "replaced" | "shop";
export const M3_EVENT: Record<M3EventKind, string> = { room: "Комната", walk: "3D-прогулка", photo: "Фото", replaced: "Заменил", shop: "Ушёл в магазин" };

/** Короткие названия месяцев («30 дек», «до 30 мар»). */
export const M3_MONTH_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"] as const;

export type M3Event =
  | { time: string; kind: "room" | "walk" | "photo" | "shop"; detail: string }   // detail: «Гостиная», «Спальня, кадр 2», «divan.ru»
  | { time: string; kind: "replaced"; from: number; to: number };                // номера товаров: «№ 10588 → № 20611»

export type M3Visit = { date: string; start: string; device: M3Device; durationSec: number; events: readonly M3Event[] };

export type M3SKartochkaInput = {
  id: string;                       // короткий номер ссылки: «7F3K-2Q»
  status: M3LinkStatus;
  company: string;
  manager: string;
  created: { date: string; time: string };   // «ГГГГ-ММ-ДД», «ЧЧ:ММ»
  visitsTotal: number;              // всего визитов
  visitsRepeat: number;             // из них повторных
  copied: number;                   // сколько раз копировали ссылку
  tourUntil: string;                // «ГГГГ-ММ-ДД» — до какого числа действует тур
  uploadId: string;                 // номер загрузки
  visits: readonly M3Visit[];       // подробные визиты в порядке макета (новые сверху), не пересортировываются
};

export type M3Row = { label: string; value: string; mono: boolean };
export type M3SKartochkaView = {
  back: string;
  title: string;                    // «Ссылка»
  id: string;
  lead: string;
  status: { label: string; tone: "success" };
  card: { heading: string; rows: M3Row[]; buttons: string[] };
  visits: {
    heading: string;
    badge: string;
    list: { header: string; events: { time: string; label: string; detail: string }[] }[];
  };
  demo: string;
};

/** Падеж по числу: 1 раз, 2–4 раза, 5–20 раз, 21 раз, 22 раза, 11–14 — всегда «раз». */
export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a >= 11 && a <= 14) return many;
  if (b === 1) return one;
  if (b >= 2 && b <= 4) return few;
  return many;
}

/** «ГГГГ-ММ-ДД» → {y, m, d}; дата не календарная или не такого вида — ошибка. */
export function parseIso(s: string): { y: number; m: number; d: number } {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (!m) throw new RangeError(`дата «${s}» не в виде ГГГГ-ММ-ДД`);
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const t = new Date(Date.UTC(y, mo - 1, d));
  if (t.getUTCFullYear() !== y || t.getUTCMonth() !== mo - 1 || t.getUTCDate() !== d) throw new RangeError(`даты «${s}» нет в календаре`);
  return { y, m: mo, d };
}

/** «2026-12-30» → «30 дек». */
export const shortDate = (iso: string): string => {
  const { m, d } = parseIso(iso);
  return `${d} ${M3_MONTH_SHORT[m - 1]}`;
};

/** Время «ЧЧ:ММ» (00:00–23:59); другое — ошибка. Возвращается как есть. */
export function clock(t: string): string {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(t)) throw new RangeError(`время «${t}» не в виде ЧЧ:ММ`);
  return t;
}

/** Сколько длился визит: 250 → «4 мин 10 с», 80 → «1 мин 20 с». Правила сверх макета: меньше минуты — «59 с»; ровно минуты — «5 мин» (без «0 с»);
 *  час и больше — «1 ч 5 мин» (секунды не пишем), ровно часы — «2 ч». Не целое или отрицательное — ошибка. */
export function duration(sec: number): string {
  if (!Number.isInteger(sec) || sec < 0) throw new RangeError(`длительность «${sec}» не годится`);
  if (sec < 60) return `${sec} с`;
  if (sec < 3600) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return s === 0 ? `${m} мин` : `${m} мин ${s} с`;
  }
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return m === 0 ? `${h} ч` : `${h} ч ${m} мин`;
}

const count = (n: number, what: string): number => {
  if (!Number.isInteger(n) || n < 0) throw new RangeError(`${what} «${n}» не годится`);
  return n;
};
const SHORT_ID = /^[0-9A-Z]{4}-[0-9A-Z]{2}$/;
const shortId = (s: string, what: string): string => {
  if (!SHORT_ID.test(s)) throw new RangeError(`${what} «${s}» не в виде «7F3K-2Q»`);
  return s;
};
const HOST = /^[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/;

function eventOf(e: M3Event): { time: string; label: string; detail: string } {
  const time = clock(e.time);
  const kind = e.kind as string;
  if (!Object.prototype.hasOwnProperty.call(M3_EVENT, kind)) throw new RangeError(`событие «${kind}» неизвестно`);
  if (e.kind === "replaced") {
    for (const n of [e.from, e.to]) if (!Number.isInteger(n) || n < 1) throw new RangeError(`номер товара «${n}» не годится`);
    return { time, label: M3_EVENT.replaced, detail: `№ ${e.from} → № ${e.to}` };
  }
  if (e.kind === "shop" && !HOST.test(e.detail)) throw new RangeError(`адрес магазина «${e.detail}» не годится`);
  if (e.detail.trim() === "") throw new RangeError("у события нет подписи");
  return { time, label: M3_EVENT[e.kind], detail: e.detail };
}

export function buildM3SKartochka(input: M3SKartochkaInput): M3SKartochkaView {
  shortId(input.id, "номер ссылки");
  shortId(input.uploadId, "номер загрузки");
  if (!Object.prototype.hasOwnProperty.call(M3_LINK_STATUS, input.status)) throw new RangeError(`статус «${input.status}» неизвестен`);
  if (input.company.trim() === "" || input.manager.trim() === "") throw new RangeError("нет компании или менеджера");
  const total = count(input.visitsTotal, "визитов");
  const repeat = count(input.visitsRepeat, "повторных");
  if (repeat > total) throw new RangeError(`повторных (${repeat}) больше, чем визитов (${total})`);
  if (input.visits.length > total) throw new RangeError(`подробных визитов (${input.visits.length}) больше, чем всего (${total})`);
  const copied = count(input.copied, "копирований");
  const st = M3_LINK_STATUS[input.status];
  return {
    back: M3_BACK,
    title: "Ссылка",
    id: input.id,
    lead: `${input.company} · ${input.manager} · ${shortDate(input.created.date)}, ${clock(input.created.time)}`,
    status: { label: st.label, tone: st.tone },
    card: {
      heading: "Ссылка",
      rows: [
        { label: "Визитов", value: `${total} · повторных ${repeat}`, mono: false },
        { label: "Копировали", value: `${copied} ${plural(copied, "раз", "раза", "раз")}`, mono: false },
        { label: "Тур действует", value: `до ${shortDate(input.tourUntil)}`, mono: false },
        { label: "Загрузка", value: input.uploadId, mono: true },
      ],
      buttons: [...M3_BUTTONS],
    },
    visits: {
      heading: "Визиты",
      badge: M3_VISITS_BADGE,
      list: input.visits.map((v) => {
        if (!Object.prototype.hasOwnProperty.call(M3_DEVICE, v.device)) throw new RangeError(`устройство «${v.device}» неизвестно`);
        return { header: `${shortDate(v.date)}, ${clock(v.start)} · ${M3_DEVICE[v.device]} · ${duration(v.durationSec)}`, events: v.events.map(eventOf) };
      }),
    },
    demo: M3_DEMO,
  };
}

/** Входные данные макета s-kartochka (условные). */
export const M3_S_KARTOCHKA_INPUT: M3SKartochkaInput = {
  id: "7F3K-2Q",
  status: "published",
  company: "Этажи",
  manager: "Иванова А.",
  created: { date: "2026-12-30", time: "14:31" },
  visitsTotal: 12,
  visitsRepeat: 4,
  copied: 2,
  tourUntil: "2027-03-30",
  uploadId: "7F3K-2Q",
  visits: [
    {
      date: "2026-12-30", start: "18:40", device: "phone", durationSec: 250,
      events: [
        { time: "18:40", kind: "room", detail: "Гостиная" },
        { time: "18:41", kind: "walk", detail: "Гостиная" },
        { time: "18:43", kind: "replaced", from: 10588, to: 20611 },
        { time: "18:44", kind: "shop", detail: "divan.ru" },
      ],
    },
    {
      date: "2026-12-30", start: "15:12", device: "pc", durationSec: 80,
      events: [
        { time: "15:12", kind: "room", detail: "Спальня" },
        { time: "15:13", kind: "photo", detail: "Спальня, кадр 2" },
      ],
    },
  ],
};

/** Ожидаемый вид — литерал из макета и izvlecheno.json (не вывод функции). */
export const M3_S_KARTOCHKA_EXPECTED: M3SKartochkaView = {
  back: "‹ Ссылки покупателей",
  title: "Ссылка",
  id: "7F3K-2Q",
  lead: "Этажи · Иванова А. · 30 дек, 14:31",
  status: { label: "опубликована", tone: "success" },
  card: {
    heading: "Ссылка",
    rows: [
      { label: "Визитов", value: "12 · повторных 4", mono: false },
      { label: "Копировали", value: "2 раза", mono: false },
      { label: "Тур действует", value: "до 30 мар", mono: false },
      { label: "Загрузка", value: "7F3K-2Q", mono: true },
    ],
    buttons: ["Открыть загрузку", "Открыть тур"],
  },
  visits: {
    heading: "Визиты",
    badge: "подробно — только владельцу",
    list: [
      {
        header: "30 дек, 18:40 · телефон · 4 мин 10 с",
        events: [
          { time: "18:40", label: "Комната", detail: "Гостиная" },
          { time: "18:41", label: "3D-прогулка", detail: "Гостиная" },
          { time: "18:43", label: "Заменил", detail: "№ 10588 → № 20611" },
          { time: "18:44", label: "Ушёл в магазин", detail: "divan.ru" },
        ],
      },
      {
        header: "30 дек, 15:12 · ПК · 1 мин 20 с",
        events: [
          { time: "15:12", label: "Комната", detail: "Спальня" },
          { time: "15:13", label: "Фото", detail: "Спальня, кадр 2" },
        ],
      },
    ],
  },
  demo: "Макет · данные условные",
};
