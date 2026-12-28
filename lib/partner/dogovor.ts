// Договор партнёра — ОДНО место правила «без договора счёт и подписку не оформляем» (Z179, ❓467 владельца; Z134 G1).
// Кто зовёт: «Пополнить» (`requestTopup`, кабинет), заявка на подписку и ежемесячный счёт подписки. Номер договора вносит админ
// («Партнёры → Пакет») или подставляет разбор подписанного договора; партнёр сам его в кабинете не пишет.

import { sql, type SQL } from "drizzle-orm";

/** Договор партнёра в карточке: номер, дата (если есть) и готовая строка «Основание» для счёта. */
export type Dogovor = { no: string; date: string | null; osnovanie: string };

/** Единственная ошибка отказа — одна на «Пополнить» и на подписку (в кабинете: «Нет договора — обратитесь к менеджеру»). */
export const NO_CONTRACT = "no_contract" as const;

const DATA_DOGOVORA = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

/** «Основание» счёта из карточки партнёра: «Договор № 12 от 25 декабря 2026 г.»; номера нет — null. */
export function osnovanieDogovora(no: string | null, dateIso: string | null): string | null {
  const n = (no ?? "").trim();
  if (!n) return null;
  return dateIso ? `Договор № ${n} от ${DATA_DOGOVORA.format(new Date(`${dateIso}T00:00:00Z`))}` : `Договор № ${n}`;
}

/**
 * ПРАВИЛО. Договор есть, когда в карточке непустой номер. Не `null` — оформлять можно, `null` — отказ `no_contract`.
 * Условие стоит ТОЛЬКО здесь; вызывающий сверяет `dogovorOf(...) === null`, а не пишет своё «если номер пуст».
 */
export function dogovorOf(no: string | null | undefined, dateIso: string | null | undefined): Dogovor | null {
  const n = (no ?? "").trim();
  const osnovanie = osnovanieDogovora(n, dateIso ?? null);
  return osnovanie ? { no: n, date: dateIso ?? null, osnovanie } : null;
}

type Ex = { execute: (q: SQL) => PromiseLike<unknown> };

/** Договор из карточки партнёра (в транзакции вызывающего, `forUpdate` — с блокировкой строки). Партнёра нет — `undefined`, договора нет — `null`. */
export async function dogovorPartnera(ex: Ex, partnerId: string, forUpdate = false): Promise<Dogovor | null | undefined> {
  const r = (await ex.execute(
    forUpdate
      ? sql`select contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date from partners where id = ${partnerId} for update`
      : sql`select contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date from partners where id = ${partnerId}`,
  )) as unknown as { contract_no: string | null; contract_date: string | null }[];
  if (!r[0]) return undefined;
  return dogovorOf(r[0].contract_no, r[0].contract_date);
}
