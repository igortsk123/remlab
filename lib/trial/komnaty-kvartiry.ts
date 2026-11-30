// Переключатель квартир на Э2 (совет 106 § 3.4): на листе 2–4 целых квартиры — воркер присылает экран КАЖДОЙ (`doc.kvartiry`, `try_etazhi.s_variantami`)
// и квартиру по умолчанию (`doc.kvartira`, её экран — сам документ). Страница показывает выбранную сразу, без нового чтения; «Далее» несёт номер.

import type { TrialKomnatyDoc } from "@/contracts/trial";

export type Kvartiry = { list: { apt: number; summa: number | null }[]; def: number | null; nuzhen: boolean };

/** Переключатель есть, если вариантов ≥ 2 и квартира по умолчанию среди них — или по умолчанию не выбрано (`vyborNuzhen`: ни одна не совпала
 *  с общей из объявления; тогда `def` null и без выбора «Далее» не уходит). Иначе null (только строка «несколько квартир» и комментарий). */
export function kvartiryOf(doc: TrialKomnatyDoc): Kvartiry | null {
  const list = (doc.kvartiry ?? []).map((v) => ({ apt: v.apt, summa: v.summa }));
  if (list.length < 2) return null;
  if (doc.vyborNuzhen) return { list, def: null, nuzhen: true };
  if (doc.kvartira === undefined || !list.some((v) => v.apt === doc.kvartira)) return null;
  return { list, def: doc.kvartira, nuzhen: false };
}

/** Экран выбранной квартиры. Общее для листа (что взято с сайта, идёт ли сверка, «несколько квартир») — из самого документа: воркер дописывает
 *  «Взято с сайта» только в него. Нет такой квартиры — сам документ. */
export function docOfKvartira(doc: TrialKomnatyDoc, apt: number | null): TrialKomnatyDoc {
  const v = apt === null ? undefined : doc.kvartiry?.find((x) => x.apt === apt);
  if (!v) return doc;
  return { ...v.doc, sajt: doc.sajt, sverka: doc.sverka, manyApts: doc.manyApts, refusal: doc.refusal };
}
