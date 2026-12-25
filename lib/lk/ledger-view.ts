// Журнал начислений для экранов «История» (партнёр) и «Начисления» (админ): чистое — типы, подписи, фильтры, CSV. Запрос — `lib/lk/ledger.ts`.
// Журнал только дописывается (`partner_limit_ledger`); исправление — новой строкой «Корректировка» с причиной. Остаток после строки — сумма всех строк до неё.

export type LedgerKind = "test" | "paid" | "comp" | "adjust" | "reserve" | "refund" | "extend" | "expire";
export type LedgerFilter = "all" | "buy" | "use" | "refund";

export const LEDGER_FILTER_LABEL: Record<LedgerFilter, string> = { all: "Все", buy: "Покупки", use: "Списания", refund: "Возвраты" };
export const LEDGER_FILTERS = Object.keys(LEDGER_FILTER_LABEL) as LedgerFilter[];

export const PAGE_STEP = 100;
export const PAGE_MAX = 2000;
export const REASON_MIN = 3;
export const REASON_MAX = 200;
export const ADJUST_MAX = 100000;

export type LedgerRow = {
  id: number;
  /** ISO, UTC. */
  at: string;
  kind: LedgerKind;
  /** Главная строка: что произошло. */
  title: string;
  /** Короткое название вида для «Начислений» админа: Оплата, Списание, Возврат, Выдан пакет, Корректировка, Продление, Компенсация, Сгорание. */
  label: string;
  /** Серая строка под ней (платёжка, причина, «не план»); пусто — нет. */
  sub: string;
  /** ± планировок. */
  qty: number;
  /** Остаток после этой строки. */
  balance: number;
  /** Только админу: кто сделал («Владелец», «API», «Кабинет», «система»). */
  who: string;
  /** Только админу: основание («Счёт № 2 · платёжка № 481», «G7xfbL · KV-101»). */
  basis: string;
};

export type LedgerResult = {
  rows: LedgerRow[];
  /** Строк в выбранном фильтре и месяце (всего, не только показанных). */
  total: number;
  /** Месяцы, в которых есть строки (ГГГГ-ММ по Москве), новые первыми. */
  months: string[];
  /** Остаток сейчас. */
  balance: number;
};

export type LedgerQuery = { filter: LedgerFilter; month: string; limit: number };
export const DEFAULT_LEDGER_QUERY: LedgerQuery = { filter: "all", month: "", limit: PAGE_STEP };

const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

export function parseLedgerQuery(sp: URLSearchParams): LedgerQuery {
  const f = sp.get("filter") ?? "all";
  const m = sp.get("month") ?? "";
  const n = Number(sp.get("limit"));
  return {
    filter: (LEDGER_FILTERS as string[]).includes(f) ? (f as LedgerFilter) : "all",
    month: MONTH_RE.test(m) ? m : "",
    limit: Number.isInteger(n) && n >= 1 ? Math.min(n, PAGE_MAX) : PAGE_STEP,
  };
}

export function ledgerParams(q: LedgerQuery): URLSearchParams {
  const p = new URLSearchParams();
  if (q.filter !== "all") p.set("filter", q.filter);
  if (q.month) p.set("month", q.month);
  if (q.limit !== PAGE_STEP) p.set("limit", String(q.limit));
  return p;
}

/** Строка попадает в фильтр: покупки — всё, что добавило планировки (в том числе плюсовая корректировка); списания — резерв, продление, минусовая корректировка и сгорание пакета (Z134, договор п. 2.5.1). */
export function inFilter(r: { kind: LedgerKind; qty: number }, f: LedgerFilter): boolean {
  if (f === "all") return true;
  if (f === "refund") return r.kind === "refund";
  if (f === "buy") return r.kind === "test" || r.kind === "paid" || r.kind === "comp" || (r.kind === "adjust" && r.qty > 0);
  return r.kind === "reserve" || r.kind === "extend" || r.kind === "expire" || (r.kind === "adjust" && r.qty < 0);
}

const MONTHS = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];
export const monthLabel = (m: string): string => (MONTH_RE.test(m) ? `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}` : "Все месяцы");

/** «+150», «−1» (настоящий минус), «0». */
export const signed = (n: number): string => (n > 0 ? `+${n}` : n < 0 ? `\u2212${Math.abs(n)}` : "0");

const rub = (n: number): string => `${new Intl.NumberFormat("ru-RU").format(n).replace(/\u00a0/g, " ")}\u00a0₽`;
export const rubles = rub;

/** «25.12.2026» из ГГГГ-ММ-ДД. */
export const ruDay = (d: string): string => (/^\d{4}-\d{2}-\d{2}$/.test(d) ? `${d.slice(8)}.${d.slice(5, 7)}.${d.slice(0, 4)}` : d);

const MSK = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
/** «25 дек, 20:25» по Москве. */
export function whenMsk(iso: string): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "—";
  const p = Object.fromEntries(MSK.formatToParts(new Date(t)).map((x) => [x.type, x.value]));
  return `${p.day} ${String(p.month).replace(/\./g, "")}, ${p.hour}:${p.minute}`;
}

const csvCell = (v: string | number): string => {
  const s = String(v);
  return /[;"\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
const MSK_FULL = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

/** CSV для Excel: UTF-8 с меткой BOM, разделитель «;», числа без пробелов. Партнёру — без колонки «Кто». */
export function ledgerCsv(rows: LedgerRow[], admin: boolean): string {
  const head = admin ? ["Когда (МСК)", "Что", "Основание", "Кто", "Планировок", "Остаток"] : ["Когда (МСК)", "Что", "Подробности", "Планировок", "Остаток"];
  const lines = [head.map(csvCell).join(";")];
  for (const r of rows) {
    const when = MSK_FULL.format(new Date(r.at)).replace(",", "");
    const cells = admin ? [when, r.label, r.basis || r.sub, r.who, r.qty, r.balance] : [when, r.title, r.sub, r.qty, r.balance];
    lines.push(cells.map(csvCell).join(";"));
  }
  return `\ufeff${lines.join("\r\n")}\r\n`;
}
