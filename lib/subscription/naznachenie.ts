// Назначение платежа и код партнёра (Приложение № 2, п. 5): по нему банк и мы связываем платёж со счётом.
// «Оплата по счёту № [номер] от [дд.мм.гггг] по договору № [номер] от [дд.мм.гггг], код партнёра [код]. Лицензионное вознаграждение, Пакет [N] шт. НДС не облагается»

import { PURPOSE_MAX, RL_PREFIX } from "@/lib/subscription/terms";
import { ruDate } from "@/lib/subscription/calendar";
import USLOVIYA from "@/lib/lk/usloviya.json";

/** Код партнёра для платёжки: постоянный `partners.id` с префиксом `RL-`. */
export const rlCode = (partnerId: string): string => `${RL_PREFIX}${partnerId}`;

export type PurposeIn = {
  invoiceNo: string;
  /** Дата счёта, ГГГГ-ММ-ДД. */
  invoiceDate: string;
  /** Договор: пусто — части «по договору …» нет (договора ещё нет в базе). */
  contractNo?: string | null;
  contractDate?: string | null;
  partnerId: string;
  qty: number;
};

export function paymentPurpose(v: PurposeIn): string {
  const contract = v.contractNo ? ` по договору № ${v.contractNo}${v.contractDate ? ` от ${ruDate(v.contractDate)}` : ""}` : "";
  const text = `Оплата по счёту № ${v.invoiceNo} от ${ruDate(v.invoiceDate)}${contract}, код партнёра ${rlCode(v.partnerId)}. ${USLOVIYA.usluga}, Пакет ${v.qty} шт. НДС не облагается`;
  if (text.length > PURPOSE_MAX) throw new Error("purpose_too_long");
  return text;
}

/** Из назначения платежа: номер счёта («по счёту № 15 …», «сч. 15», «счет 15 от…») и код партнёра («RL-etazhi»). */
export function parsePurpose(text: string): { invoiceNo: string | null; code: string | null } {
  const t = text.replace(/\s+/g, " ");
  // «договору № 3» не должен сойти за счёт: ищем слово «счёт/счет/сч.» и номер сразу после него
  const inv = /(?:^|[^а-яёa-z])(?:сч[её]ту?|сч\.?)\s*(?:№|N|no\.?|#)?\s*([A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9\-/]*)/i.exec(t);
  const code = new RegExp(`${RL_PREFIX}([a-z0-9][a-z0-9-]*)`, "i").exec(t);
  return { invoiceNo: inv ? inv[1]!.replace(/[-/]+$/, "") : null, code: code ? code[1]!.toLowerCase() : null };
}
