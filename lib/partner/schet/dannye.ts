// Данные счёта на оплату (Z120, владелец TG 5225): что передаёт кабинет партнёра и как считаем суммы и НДС.
// Деньги внутри — целые копейки; на входе цена — в рублях (до копеек), количество — до 3 знаков (1С так же).

import { z } from "zod";

const stroka = (imya: string, max = 300) => z.string().trim().min(1, `${imya}: пусто`).max(max, `${imya}: длиннее ${max} знаков`);
const cifry = (imya: string, dliny: number[]) =>
  z
    .string()
    .trim()
    .refine((s) => /^\d+$/.test(s) && dliny.includes(s.length), `${imya}: ${dliny.join(" или ")} цифр`);

/** Сторона счёта: поставщик (мы) или покупатель (партнёр). КПП у ИП нет. */
export const StoronaSchema = z.object({
  nazvanie: stroka("название"),
  inn: cifry("ИНН", [10, 12]),
  kpp: cifry("КПП", [9]).optional(),
  /** ОГРН (13 цифр) или ОГРНИП (15). */
  ogrn: cifry("ОГРН/ОГРНИП", [13, 15]).optional(),
  adres: stroka("адрес").optional(),
  telefon: stroka("телефон", 60).optional(),
});

/** Банк получателя: название, БИК, корр. счёт, расчётный счёт. */
export const BankSchema = z.object({
  nazvanie: stroka("банк"),
  bik: cifry("БИК", [9]),
  korSchet: cifry("корр. счёт", [20]),
  schet: cifry("расчётный счёт", [20]),
});

const DENGI_MAX = 999_999_999_999.99;
export const PozitsiyaSchema = z.object({
  nazvanie: stroka("товар или услуга", 1000),
  kolvo: z.number().positive("количество > 0").max(1e9).refine((n) => Math.abs(Math.round(n * 1000) - n * 1000) < 1e-6, "количество: до 3 знаков после запятой"),
  ed: stroka("единица", 20).default("шт"),
  cena: z.number().min(0, "цена ≥ 0").max(DENGI_MAX).refine((n) => Math.abs(Math.round(n * 100) - n * 100) < 1e-6, "цена: до копеек"),
});

/** НДС: ставка в процентах (20, 10, 7, 5, 0) или null — «Без налога (НДС)». `vCene` — НДС уже в цене (как обычно) или сверху. */
export const NdsSchema = z.object({
  stavka: z.union([z.literal(20), z.literal(10), z.literal(7), z.literal(5), z.literal(0), z.null()]),
  vCene: z.boolean().default(true),
});

export const PodpisSchema = z.object({ dolzhnost: stroka("должность", 60), fio: stroka("ФИО", 80) });

export const SchetSchema = z.object({
  nomer: stroka("номер счёта", 40),
  /** Дата счёта: YYYY-MM-DD. */
  data: z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "дата: ГГГГ-ММ-ДД").refine((s) => {
      const d = new Date(`${s}T00:00:00Z`);
      return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === s; // 30 февраля Date «переносит» на март — не пускаем
    }, "дата: нет такого дня"),
  bank: BankSchema,
  postavshchik: StoronaSchema,
  pokupatel: StoronaSchema,
  /** «Основание»: договор, оферта. */
  osnovanie: stroka("основание").optional(),
  pozicii: z.array(PozitsiyaSchema).min(1, "нужна хотя бы одна позиция").max(500),
  nds: NdsSchema,
  /** Строки под суммой прописью: срок оплаты, назначение платежа. */
  usloviya: z.array(stroka("условие", 500)).max(10).default([]),
  /** Подписи внизу: «Руководитель», «Бухгалтер» (у ИП — «Предприниматель»). */
  podpisi: z.array(PodpisSchema).min(1).max(3),
});

export type Storona = z.output<typeof StoronaSchema>;
export type SchetVhod = z.input<typeof SchetSchema>;
export type Schet = z.output<typeof SchetSchema>;

export type StrokaItoga = { n: number; nazvanie: string; kolvo: number; ed: string; cenaKop: number; summaKop: number };
export type Itogi = {
  stroki: StrokaItoga[];
  /** Сумма строк таблицы («Итого»). */
  itogoKop: number;
  /** НДС: null — без НДС. */
  ndsKop: number | null;
  /** «Всего к оплате». */
  vsegoKop: number;
};

/** Суммы счёта: строка = цена × количество (до копейки); НДС — с итога, как в счёте 1С: в цене — итог × ставка / (100 + ставка), сверху — итог × ставка / 100. */
export function poschitat(s: Schet): Itogi {
  const stroki = s.pozicii.map((p, i) => {
    const cenaKop = Math.round(p.cena * 100);
    const kolvoTys = Math.round(p.kolvo * 1000);
    return { n: i + 1, nazvanie: p.nazvanie, kolvo: kolvoTys / 1000, ed: p.ed, cenaKop, summaKop: Math.round((cenaKop * kolvoTys) / 1000) };
  });
  const itogoKop = stroki.reduce((a, r) => a + r.summaKop, 0);
  const st = s.nds.stavka;
  if (st === null) return { stroki, itogoKop, ndsKop: null, vsegoKop: itogoKop };
  const ndsKop = s.nds.vCene ? Math.round((itogoKop * st) / (100 + st)) : Math.round((itogoKop * st) / 100);
  return { stroki, itogoKop, ndsKop, vsegoKop: s.nds.vCene ? itogoKop : itogoKop + ndsKop };
}

/** 1234567 коп. → «12 345,67» (пробел между тысячами — как в 1С). */
export function rubli(kop: number): string {
  const r = Math.floor(kop / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return `${r},${String(kop % 100).padStart(2, "0")}`;
}

/** Количество: 2 → «2», 1.5 → «1,5». */
export function kolvoStr(n: number): string {
  return String(n).replace(".", ",");
}

const MESYACY = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
/** «2026-12-24» → «24 декабря 2026 г.» */
export function dataStr(iso: string): string {
  const [g, m, d] = iso.split("-").map(Number) as [number, number, number];
  return `${d} ${MESYACY[m - 1]} ${g} г.`;
}
