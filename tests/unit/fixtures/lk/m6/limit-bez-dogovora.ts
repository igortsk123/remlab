// Данные состояния «Лимит · без договора» (план Астры № 571, M6, состояние limit-bez-dogovora; Z3337): вход экрана `components/lk/LimitView.tsx` и то, что на экране должно получиться.
// Источник — макет (maket-vse/sverka-en-dannye/izvlecheno.json → m6.states["limit-bez-dogovora"]): кнопка «Пополнить» неактивна, под ней «Счёт выставим после договора — обратитесь к менеджеру.»,
// «Пакет «Платный»» и «Планировки ещё не выданы.», «14 дней · всего 0», «17 дек» … «Сегодня · 0», легенда «осталось 1 и меньше». Компания условная, реквизитов и адресов нет.
// Файл самостоятельный (чужие фикстуры `limit-norma` и другие не подключает). Тест — `tests/unit/lk-fixture-m6-limit-bez-dogovora.test.ts`.
//
// `limitBezDogovoraView` — чистая функция «вход → вид»: числа, даты и подпись про договор берёт у помощников экрана (`lib/lk/limit-view.ts`, `lib/lk/dates.ts`).
// `LIMIT_BEZ_DOGOVORA_VID` — независимо записанный ответ по макету.
//
// НАХОДКА (экран не менялся, ведущему): пакета нет вовсе (остаток 0, пополнений 0), а `stateOf(0, 0)` = «exhausted» (lib/admin/partners-view.ts `statusOf`: остаток ≤ 0 → «exhausted»),
// и сервер (`lib/lk/limit.ts`) отдаёт `state: "exhausted"`. Поэтому экран над карточкой рисует красную полосу «Пакет закончился … (0 планировок) закончился: новые планировки не принимаются…»,
// а в макете её нет — у нового партнёра без договора «закончился» звучит неверно: ничего ещё не выдавалось. Вход ниже — ровно то, что отдаёт сервер; ответ `banner: "exhausted"` — то, что нарисует экран;
// `MAKET_BANNER = "none"` — что нарисовано в макете. Поправят экран (показывать полосу только при size > 0) — поменяют `banner` здесь и тест подскажет.

import { fmtDay } from "@/lib/lk/dates";
import { NO_CONTRACT_TEXT, barHeights, legendLow, limitNumbers, lowAtOf, plan, shortDate, stateOf, total14, type LimitData, type LimitState } from "@/lib/lk/limit-view";
import { num } from "@/lib/admin/partners-view";

/** Сегодня — 30 дек 2026; 14 дней с 17 дек по 30 дек, расходов нет. */
export const LIMIT_BEZ_DOGOVORA_DNI: { day: string; n: number }[] = Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${String(17 + i).padStart(2, "0")}`, n: 0 }));

/** Вход экрана: пакетов и пополнений нет, договора нет (`needContract`), письмо «мало» включено. */
export const LIMIT_BEZ_DOGOVORA_VHOD: LimitData = {
  name: "Условный партнёр",
  size: 0,
  remaining: 0,
  pack: "test",
  state: "exhausted",
  lastTopup: 0,
  issuedAt: null,
  lowAt: 1,
  lowMail: true,
  mailSent: false,
  days: LIMIT_BEZ_DOGOVORA_DNI,
  request: null,
  packages: [],
  burned: 0,
  nearest: null,
  buyer: { name: "", inn: "", kpp: "" },
  needContract: true,
};

export type LimitBezDogovoraVid = {
  /** Пакет не выдан: вместо цифр и полосы одна строка «Планировки ещё не выданы…». */
  pusto: boolean;
  /** «Пополнить» нажать нельзя, пока нет договора (шапка, полоса, низ на телефоне). */
  popolnitNelzya: boolean;
  /** Подпись про договор под кнопкой; при договоре — null. */
  podpis: string | null;
  /** Плитки цен неактивны, вместо «Выберите объём — выставим счёт.» — та же подпись про договор. */
  cenyNeaktivny: boolean;
  /** Что нарисует экран над карточкой (по входу сервера); в макете полосы нет. */
  banner: "none" | "low" | "exhausted";
  state: LimitState;
  big: string;
  of: string;
  bar: number;
  legendLow: string;
  days: { total: string; first: string; today: string; heights: number[] };
  packages: string[];
  nearest: string | null;
  issued: string | null;
};

/** Что нарисовано в макете над карточкой (полосы нет). */
export const MAKET_BANNER = "none" as const;

export function limitBezDogovoraView(d: LimitData): LimitBezDogovoraVid {
  const n = limitNumbers(d.remaining, d.size);
  const state = stateOf(d.remaining, d.lastTopup);
  const last = d.days.length - 1;
  return {
    pusto: d.size === 0,
    popolnitNelzya: d.needContract,
    podpis: d.needContract ? NO_CONTRACT_TEXT.ru : null,
    cenyNeaktivny: d.needContract,
    banner: state === "active" ? "none" : state === "low" ? "low" : "exhausted",
    state,
    big: num(n.big),
    of: num(n.of),
    bar: n.barPercent,
    legendLow: legendLow(lowAtOf(d.lastTopup)),
    days: {
      total: num(total14(d.days)),
      first: shortDate(`${d.days[0]!.day}T12:00:00Z`),
      today: `Сегодня · ${num(d.days[last]!.n)}`,
      heights: barHeights(d.days),
    },
    packages: d.packages.map((x) => `${plan(x.qty)} · ${fmtDay(x.at)}`),
    nearest: d.nearest ? `${plan(d.nearest.qty)} ${fmtDay(d.nearest.at)}` : null,
    issued: d.issuedAt ? shortDate(d.issuedAt) : null,
  };
}

/** Ответ, записанный независимо от кода — по макету («Счёт выставим после договора — обратитесь к менеджеру.», «всего 0», «17 дек», «Сегодня · 0», «осталось 1 и меньше»)
 *  и по тому, что сервер отдаёт пустому партнёру (`banner: "exhausted"`, см. находку в шапке). */
export const LIMIT_BEZ_DOGOVORA_VID: LimitBezDogovoraVid = {
  pusto: true,
  popolnitNelzya: true,
  podpis: "Счёт выставим после договора — обратитесь к менеджеру.",
  cenyNeaktivny: true,
  banner: "exhausted",
  state: "exhausted",
  big: "0",
  of: "0",
  bar: 0,
  legendLow: "осталось 1 и меньше",
  days: { total: "0", first: "17 дек", today: "Сегодня · 0", heights: new Array<number>(14).fill(0) },
  packages: [],
  nearest: null,
  issued: null,
};
