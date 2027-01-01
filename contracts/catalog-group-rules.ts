// Контракт «правила по группам» (Z3478, план Астры 31.12 № 131, экран M8 «Правила по группам», ADR-0587).
// Для каждой группы товаров четыре правила (звенья конвейера): меш, фактура, покраска, размеры. У правила есть значение и СТАТУС:
// «действует» (согласовано и в коде есть), «не реализовано» (согласовано, а в коде нет или другое значение), «нужно решение» (решения нет).
// Согласованное и ещё не реализованное различаются статусом, а не текстом: экран считает «N расхождений с кодом» по статусам, а не по словам.
// Только описание данных: ручек, чтения файлов и экранов здесь нет. Группа — `contracts/catalog-groups.ts` (задача 130, принята).
// Источник — версионированный снимок паспортов групп (читаем; из кабинета правила не меняем: план Астры § 1.4, экран 17).

import { z } from "zod";
import { idGruppy, snimokGrupp, tipIstochnikaPravila } from "@/contracts/catalog-groups";
import { svezhest } from "@/contracts/magaziny";

/** Четыре звена, по которым у группы есть правило (колонки таблицы M8). Порядок — порядок колонок. */
export const BLOKI_PRAVIL = ["mesh", "faktura", "pokraska", "razmery"] as const;
export const blokPravila = z.enum(BLOKI_PRAVIL);
export type BlokPravila = z.infer<typeof blokPravila>;

/** Допустимые значения правила по звену (переключатель на карточке группы). Значения другого звена не принимаем. */
export const ZNACHENIYA_PRAVIL = {
  /** «Делать» — товар встаёт в очередь на модель; «плоскостью» — на плане плоскость; «вырезка»; «без 3D». */
  mesh: ["delat", "ploskostyu", "vyrezka", "bez_3d"],
  /** Откуда материал: ткань с фото, библиотека или цвет панелей. */
  faktura: ["s_foto", "biblioteka", "cvet_panelej"],
  /** Включена, наблюдаем или выключена. */
  pokraska: ["vklyuchena", "nablyudaem", "vyklyuchena"],
  /** Подтягивать модель под карточку или не трогать. */
  razmery: ["podtyagivat", "ne_trogat"],
} as const satisfies Record<BlokPravila, readonly string[]>;

/**
 * Статус правила относительно кода:
 * - `deystvuet` — согласовано, код делает то же (экран: «Действует»);
 * - `ne_realizovano` — согласовано, но в коде нет или в коде другое (экран: «Не в коде», «В коде 8 %»);
 * - `nuzhno_reshenie` — решения владельца нет, значения у правила нет (экран: «Нужно решение»).
 */
export const STATUSY_PRAVIL = ["deystvuet", "ne_realizovano", "nuzhno_reshenie"] as const;
export const statusPravila = z.enum(STATUSY_PRAVIL);
export type StatusPravila = z.infer<typeof statusPravila>;

/** Откуда решение: тот же набор, что у ссылки группы на правило (ADR, паспорт типа, план, урок). */
export const istochnikResheniya = z.object({ tip: tipIstochnikaPravila, ssylka: z.string().trim().min(1) });
export type IstochnikResheniya = z.infer<typeof istochnikResheniya>;

/** Строгая дата YYYY-MM-DD: ровно 4+2+2 цифры без хвоста и существующий день календаря (2026-02-30 и 2026-13-01 — отказ). */
export const dataGgmmdd = z
  .string()
  .regex(/^\d{4}-\d{2}-\d{2}$/, "дата — YYYY-MM-DD")
  .refine((s) => {
    const [g, m, d] = s.split("-").map(Number) as [number, number, number];
    const t = new Date(Date.UTC(g, m - 1, d));
    return t.getUTCFullYear() === g && t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
  }, "такой даты нет в календаре");

/** Одно правило группы по одному звену. Значение проверяется против звена в `gruppaPravil`. */
export const pravilo = z.object({
  /** Значение из `ZNACHENIYA_PRAVIL[звено]`; `null` — решения нет (только у `nuzhno_reshenie`). */
  znachenie: z.string().nullable(),
  status: statusPravila,
  /** Что делает код сейчас, словами экрана: «8 %», «старый путь»; `null` — в коде этого нет («в коде нет»). У `deystvuet` не `null`. */
  v_kode: z.string().trim().min(1).nullable(),
  /** Кто и когда решил; `null` — решения нет (у `nuzhno_reshenie`) или паспорт даты не хранит. */
  reshenie: istochnikResheniya.nullable(),
  /** С какой даты правило действует (YYYY-MM-DD); `null` — «Дата не записана». */
  s_daty: dataGgmmdd.nullable(),
});
export type Pravilo = z.infer<typeof pravilo>;

/** Правила группы: ровно по одному на звено (ключи фиксированы, лишнего ключа нет). */
export const pravilaGruppy = z
  .object({ mesh: pravilo, faktura: pravilo, pokraska: pravilo, razmery: pravilo })
  .strict();
export type PravilaGruppy = z.infer<typeof pravilaGruppy>;

/** Сколько правил в каждом статусе. */
export const svodkaPravil = z.object({
  deystvuet: z.number().int().min(0),
  ne_realizovano: z.number().int().min(0),
  nuzhno_reshenie: z.number().int().min(0),
});
export type SvodkaPravil = z.infer<typeof svodkaPravil>;

/** Правило согласовано (есть решение), но в коде его ещё нет — то, что экран называет «расхождением с кодом». */
export function raskhozhdenie(p: Pick<Pravilo, "status">): boolean {
  return p.status === "ne_realizovano";
}

/** Согласовано ли правило вообще: «действует» и «не реализовано» — да, «нужно решение» — нет. */
export function soglasovano(p: Pick<Pravilo, "status">): boolean {
  return p.status !== "nuzhno_reshenie";
}

/** Считает правила по статусам. Единственное место подсчёта: и контракт, и экран берут число отсюда. */
export function posvodke(gruppy: readonly { pravila: PravilaGruppy }[]): SvodkaPravil {
  const s: SvodkaPravil = { deystvuet: 0, ne_realizovano: 0, nuzhno_reshenie: 0 };
  for (const g of gruppy) for (const b of BLOKI_PRAVIL) s[g.pravila[b].status] += 1;
  return s;
}

/** Правила целостности одной группы: значение по звену, статус ↔ значение, код и решение. */
function proveritPravila(pr: PravilaGruppy, ctx: z.RefinementCtx, prefix: (string | number)[]): void {
  for (const b of BLOKI_PRAVIL) {
    const p = pr[b];
    const put = [...prefix, b];
    const dopustimo: readonly string[] = ZNACHENIYA_PRAVIL[b];
    if (p.status === "nuzhno_reshenie") {
      if (p.znachenie !== null) ctx.addIssue({ code: "custom", path: [...put, "znachenie"], message: "у «нужно решение» значения нет" });
      if (p.reshenie !== null) ctx.addIssue({ code: "custom", path: [...put, "reshenie"], message: "у «нужно решение» решения нет" });
      if (p.s_daty !== null) ctx.addIssue({ code: "custom", path: [...put, "s_daty"], message: "у «нужно решение» даты нет" });
      continue;
    }
    if (p.znachenie === null) {
      ctx.addIssue({ code: "custom", path: [...put, "znachenie"], message: "у согласованного правила нужно значение" });
    } else if (!dopustimo.includes(p.znachenie)) {
      ctx.addIssue({ code: "custom", path: [...put, "znachenie"], message: `значение «${p.znachenie}» не бывает у звена ${b}` });
    }
    if (p.status === "deystvuet" && p.v_kode === null) {
      ctx.addIssue({ code: "custom", path: [...put, "v_kode"], message: "«действует» — значит код это делает; что именно, нужно назвать" });
    }
    if (p.reshenie === null) {
      ctx.addIssue({ code: "custom", path: [...put, "reshenie"], message: "согласованное правило называет источник решения" });
    }
  }
}

/** Семейство группы по строке таблицы: «мягкое», «каркасное», «плоское» — подпись раздела, не класс материала. */
export const semejstvo = z.string().trim().min(1);

/** Строка таблицы «Правила по группам». */
export const gruppaPravil = z
  .object({
    /** Группа из контракта групп (`catalog-groups`). */
    gruppa: idGruppy,
    nazvanie: z.string().trim().min(1),
    semejstvo,
    pravila: pravilaGruppy,
  })
  .superRefine((g, ctx) => proveritPravila(g.pravila, ctx, ["pravila"]));
export type GruppaPravil = z.infer<typeof gruppaPravil>;

/** Расхождение с кодом словами для подсказки над таблицей («Фактура: решение 29.12 есть, переключателя в коде нет»). */
export const raskhozhdenieTekst = z.object({ blok: blokPravila, tekst: z.string().trim().min(1) });
export type RaskhozhdenieTekst = z.infer<typeof raskhozhdenieTekst>;

/** Ответ `/api/admin/product-group-rules`. */
export const pravilaOtvet = z
  .object({
    svezhest,
    snimok: snimokGrupp,
    gruppy: z.array(gruppaPravil),
    /** Итог по всем правилам всех групп; обязан совпасть с пересчётом по строкам (`posvodke`). */
    svodka: svodkaPravil,
    /** Расхождения с кодом словами: по одному на звено, где есть `ne_realizovano`. Пусто, если расхождений нет. */
    raskhozhdeniya: z.array(raskhozhdenieTekst),
  })
  .superRefine((o, ctx) => {
    const id = new Set<string>();
    for (const [i, g] of o.gruppy.entries()) {
      if (id.has(g.gruppa)) ctx.addIssue({ code: "custom", path: ["gruppy", i, "gruppa"], message: `группа ${g.gruppa} указана дважды` });
      id.add(g.gruppa);
    }
    const fakt = posvodke(o.gruppy);
    for (const k of STATUSY_PRAVIL) {
      if (o.svodka[k] !== fakt[k]) {
        ctx.addIssue({ code: "custom", path: ["svodka", k], message: `в сводке ${o.svodka[k]}, по строкам ${fakt[k]}` });
      }
    }
    const bloki = new Set<BlokPravila>();
    for (const [i, r] of o.raskhozhdeniya.entries()) {
      if (bloki.has(r.blok)) ctx.addIssue({ code: "custom", path: ["raskhozhdeniya", i, "blok"], message: `расхождение по звену ${r.blok} указано дважды` });
      bloki.add(r.blok);
      if (!o.gruppy.some((g) => raskhozhdenie(g.pravila[r.blok]))) {
        ctx.addIssue({ code: "custom", path: ["raskhozhdeniya", i, "blok"], message: `по звену ${r.blok} нет ни одного «не реализовано»` });
      }
    }
    for (const b of BLOKI_PRAVIL) {
      if (o.gruppy.some((g) => raskhozhdenie(g.pravila[b])) && !bloki.has(b)) {
        ctx.addIssue({ code: "custom", path: ["raskhozhdeniya"], message: `по звену ${b} есть «не реализовано», а текста расхождения нет` });
      }
    }
  });
export type PravilaOtvet = z.infer<typeof pravilaOtvet>;
