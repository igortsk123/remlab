// Настройка счёта на оплату партнёру (Z120): реквизиты продавца, банк, НДС, нумерация, подписи — один источник, `nastrojki.json` рядом.
// В коде реквизиты не зашиты: поменять банк, ставку НДС или начало нумерации — правка одного файла (её проверяет Zod и тест).
// Кабинет (рабочий 6) зовёт `schetPartneru({ poryadkovyj, data, pokupatel, pozicii })` — остальное берётся отсюда.

import { z } from "zod";
import { BankSchema, NdsSchema, PodpisSchema, StoronaSchema, type SchetVhod } from "./dannye";
import FAJL from "./nastrojki.json";

export const NastrojkiSchema = z.object({
  prodavec: StoronaSchema,
  bank: BankSchema,
  nds: NdsSchema,
  /** Номер счёта: `nachalo` — первый номер; `shablon` — вид, {n} — порядковый, {god} — год даты счёта (напр. «RL-{god}-{n}»). */
  nomer: z.object({
    nachalo: z.number().int().min(1),
    shablon: z.string().trim().min(1).max(40).refine((s) => s.includes("{n}"), "шаблон номера: нужен {n}"),
  }),
  podpisi: z.array(PodpisSchema).min(1).max(3),
  usloviya: z.array(z.string().trim().min(1).max(500)).max(10).default([]),
});
export type Nastrojki = z.output<typeof NastrojkiSchema>;

let kesh: Nastrojki | null = null;
/** Настройка из `nastrojki.json`, проверенная; ошибка в файле — исключение сразу, а не кривой счёт. */
export function nastrojkiScheta(): Nastrojki {
  if (kesh === null) kesh = NastrojkiSchema.parse(FAJL);
  return kesh;
}

/** Номер счёта по порядковому (первый — `nomer.nachalo`; счётчик ведёт кабинет) и шаблону настройки. */
export function nomerScheta(poryadkovyj: number, data: string, n: Nastrojki = nastrojkiScheta()): string {
  if (!Number.isSafeInteger(poryadkovyj) || poryadkovyj < n.nomer.nachalo)
    throw new Error(`номер счёта: порядковый ${poryadkovyj} меньше первого номера ${n.nomer.nachalo}`);
  return n.nomer.shablon.replaceAll("{n}", String(poryadkovyj)).replaceAll("{god}", data.slice(0, 4));
}

export type SchetPartneruVhod = {
  /** Порядковый номер счёта из счётчика кабинета (≥ `nomer.nachalo`). */
  poryadkovyj: number;
  /** Дата счёта, ГГГГ-ММ-ДД. */
  data: string;
  pokupatel: SchetVhod["pokupatel"];
  pozicii: SchetVhod["pozicii"];
  osnovanie?: string;
  /** Дополнительно к `usloviya` настройки (срок оплаты этого счёта и т. п.). */
  usloviya?: string[];
};

/** Данные счёта партнёру: продавец, банк, НДС, подписи — из настройки; покупатель и позиции — от кабинета. */
export function dannyeSchetaPartneru(v: SchetPartneruVhod, n: Nastrojki = nastrojkiScheta()): SchetVhod {
  return {
    nomer: nomerScheta(v.poryadkovyj, v.data, n),
    data: v.data,
    bank: n.bank,
    postavshchik: n.prodavec,
    pokupatel: v.pokupatel,
    osnovanie: v.osnovanie,
    pozicii: v.pozicii,
    nds: n.nds,
    usloviya: [...n.usloviya, ...(v.usloviya ?? [])],
    podpisi: n.podpisi,
  };
}
