// Контракт анкеты товара (М14, план Астры № 129): что карточка товара в каталоге ЛК может знать об анкете и как это различать.
// Четыре вида, и ни один не заменяет другой: результат · спор · отсутствие · ошибка. Главное — «пусто» не равно «нет»:
// анкета без ответов результатом не считается, а «не запускалась» и «запуск упал» — разные причины и разные слова на экране.
// Откуда берутся данные анкеты в снимке каталога, пока не определено (в репозитории источника нет) — контракт описывает форму, которую
// экран получает от `contracts/magaziny.ts`; поля источника подключаются отдельной задачей. Имена — в духе соседних контрактов.

import { z } from "zod";

/** Четыре вида анкеты. Порядок — порядок показа в списке причин. */
export const ANKETA_VIDY = ["rezultat", "spor", "otsutstvie", "oshibka"] as const;
export const anketaVid = z.enum(ANKETA_VIDY);
export type AnketaVid = z.infer<typeof anketaVid>;

/** Слова экрана для вида (одно место, чтобы список, карточка и фильтр не разошлись). */
export const ANKETA_PODPIS: Record<AnketaVid, string> = {
  rezultat: "Анкета заполнена",
  spor: "Оценки расходятся",
  otsutstvie: "Анкеты нет",
  oshibka: "Анкета не получилась",
};

/** Предел числа вопросов: защита от мусорного снимка (в анкете десятки вопросов, не тысячи). */
export const ANKETA_MAKS_VOPROSOV = 60;
const klyuchVoprosa = z.string().regex(/^[a-z][a-z0-9_]{0,39}$/);
const otvet = z.string().trim().min(1).max(200);
/** Время события, ISO UTC («2026-12-31T21:00:00Z»); без часового пояса не принимается. */
const kogda = z.string().datetime();

/** Один вопрос и принятый ответ. */
export const anketaOtvet = z.object({ vopros: klyuchVoprosa, otvet }).strict();
export type AnketaOtvet = z.infer<typeof anketaOtvet>;

/** Один вопрос, по которому две оценки разошлись: ответ первой (`a`) и второй (`b`). Одинаковые ответы спором не считаются. */
export const anketaRaznoglasie = z
  .object({ vopros: klyuchVoprosa, a: otvet, b: otvet })
  .strict()
  .refine((r) => r.a !== r.b, { message: "ответы совпали — это не расхождение", path: ["b"] });
export type AnketaRaznoglasie = z.infer<typeof anketaRaznoglasie>;

/** Почему анкеты нет (это не сбой): ещё не запускалась · нет фото для анкеты · товару анкета не нужна. */
export const anketaPrichinaOtsutstviya = z.enum(["ne_zapuskalas", "net_foto", "ne_nuzhna"]);
export type AnketaPrichinaOtsutstviya = z.infer<typeof anketaPrichinaOtsutstviya>;

/** Почему запуск не удался (это сбой): пустой ответ · ответ не разобрался · не уложились во время · служба не отвечала. */
export const anketaKodOshibki = z.enum(["otvet_pustoj", "otvet_nechitaem", "tajm_aut", "nedostupno"]);
export type AnketaKodOshibki = z.infer<typeof anketaKodOshibki>;

const unikalnye = (vse: string[]) => new Set(vse).size === vse.length;

/** Результат: хотя бы один ответ, вопросы не повторяются. */
export const anketaRezultat = z
  .object({ vid: z.literal("rezultat"), otvety: z.array(anketaOtvet).min(1).max(ANKETA_MAKS_VOPROSOV), kogda })
  .strict()
  .refine((a) => unikalnye(a.otvety.map((o) => o.vopros)), { message: "вопрос повторяется", path: ["otvety"] });
export type AnketaRezultat = z.infer<typeof anketaRezultat>;

/** Спор: хотя бы одно расхождение; `soglasovano` — вопросы, где оценки совпали (может быть пусто); один вопрос не может быть и там, и там. */
export const anketaSpor = z
  .object({
    vid: z.literal("spor"),
    soglasovano: z.array(anketaOtvet).max(ANKETA_MAKS_VOPROSOV),
    raznoglasiya: z.array(anketaRaznoglasie).min(1).max(ANKETA_MAKS_VOPROSOV),
    kogda,
  })
  .strict()
  .refine((a) => unikalnye([...a.soglasovano.map((o) => o.vopros), ...a.raznoglasiya.map((r) => r.vopros)]), {
    message: "вопрос повторяется или стоит и в согласованных, и в расхождениях",
    path: ["raznoglasiya"],
  });
export type AnketaSpor = z.infer<typeof anketaSpor>;

/** Отсутствие: причина, без времени и без текста ошибки — ничего не запускалось. */
export const anketaOtsutstvie = z.object({ vid: z.literal("otsutstvie"), prichina: anketaPrichinaOtsutstviya }).strict();
export type AnketaOtsutstvie = z.infer<typeof anketaOtsutstvie>;

/** Ошибка: код из закрытого списка; `tekst` — короткая подпись для экрана (≤200), внутренности исключения сюда не попадают. */
export const anketaOshibka = z
  .object({ vid: z.literal("oshibka"), kod: anketaKodOshibki, tekst: z.string().trim().min(1).max(200).nullable(), kogda })
  .strict();
export type AnketaOshibka = z.infer<typeof anketaOshibka>;

/** Анкета товара — ровно один из четырёх видов, различается по `vid`. */
export const anketa = z.discriminatedUnion("vid", [anketaRezultat, anketaSpor, anketaOtsutstvie, anketaOshibka]);
export type Anketa = z.infer<typeof anketa>;

/** Подпись для экрана: слово вида, для ошибки и отсутствия — с причиной. Одна функция на список и карточку. */
const PODPIS_OTSUTSTVIYA: Record<AnketaPrichinaOtsutstviya, string> = {
  ne_zapuskalas: "ещё не запускалась",
  net_foto: "нет фото",
  ne_nuzhna: "товару не нужна",
};
export function anketaPodpis(a: Anketa): string {
  const slovo = ANKETA_PODPIS[a.vid];
  if (a.vid === "otsutstvie") return `${slovo}: ${PODPIS_OTSUTSTVIYA[a.prichina]}`;
  if (a.vid === "spor") return `${slovo}: ${a.raznoglasiya.length}`;
  return slovo;
}
