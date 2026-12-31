// Контракт «отложенные товары» (план Астры № 127, раздел M14 «Отложенные товары и анкета» — `T-20261231-astra-plan-lk/otvet.md`).
// Отложенный товар — тот, что пока нельзя честно показать или поставить в сцену. У каждого записаны: причина, доступный размер, состояние и дата.
// Правила не новые, взяты из `core/stock-and-dims.md`: размер не придумывается (нет данных — null, не 0); сбой или 404 сайта ≠ «нет в наличии»; антибот — «неизвестно».
// ВАЖНО: список причин ниже собран из этих правил, а не из готового поля конвейера (такого поля в коде нет) — перед подключением данных сверить с c3.
// Только описание: чтение снимка и экран подключают другие задачи плана.

import { z } from "zod";

/** Почему товар отложен. */
export const PRICHINY_OTLOZHENIYA = ["net_razmera", "net_v_nalichii", "neizvestno_antibot", "sajt_ne_otvechaet", "propal_iz_fida"] as const;
export const prichinaOtlozheniya = z.enum(PRICHINY_OTLOZHENIYA);
export type PrichinaOtlozheniya = z.infer<typeof prichinaOtlozheniya>;

/** Откуда взят размер (`dims_evidence.<ось>.source`, ADR-0310): из каталога, из тройки в названии, выведенный «чтобы влезло» или с чертежа. */
export const ISTOCHNIKI_RAZMERA = ["katalog", "nazvanie", "role_prior", "shape_rule", "drawing"] as const;
export const istochnikRazmera = z.enum(ISTOCHNIKI_RAZMERA);

/** Одна ось в сантиметрах: число больше нуля или `null` — «размера нет». Ноль и минус не бывают. */
const os = z.number().positive().nullable();

/** Размер, который у товара есть сейчас. Оси без данных — `null`, их не достраиваем. `istochnik: null` — размера нет совсем. */
export const dostupnyjRazmer = z
  .object({ sh: os, g: os, v: os, istochnik: istochnikRazmera.nullable() })
  .refine((r) => (r.istochnik === null) === (r.sh === null && r.g === null && r.v === null), { message: "источник указан тогда и только тогда, когда есть хотя бы одна ось" });
export type DostupnyjRazmer = z.infer<typeof dostupnyjRazmer>;

/** Наличие по последней проверке (`availability_state`): есть, нет или неизвестно. Сбой сайта и антибот — только «неизвестно». */
export const SOSTOYANIYA_NALICHIYA = ["v_nalichii", "net_v_nalichii", "neizvestno"] as const;
export const sostoyanieNalichiya = z.enum(SOSTOYANIYA_NALICHIYA);
export type SostoyanieNalichiya = z.infer<typeof sostoyanieNalichiya>;

export const otlozhennyjTovar = z
  .object({
    /** Номер товара в каталоге. */
    id: z.number().int(),
    /** mid магазина (`products.shop_mid`). */
    shop_mid: z.number().int(),
    nazvanie: z.string(),
    prichina: prichinaOtlozheniya,
    razmer: dostupnyjRazmer,
    sostoyanie: sostoyanieNalichiya,
    /** Когда состояние проверено в последний раз (`stock_evidence_at`), ISO UTC. */
    data: z.string().datetime(),
  })
  .superRefine((t, ctx) => {
    const bezRazmera = t.razmer.sh === null || t.razmer.g === null;
    if (t.prichina === "net_razmera" && !bezRazmera) ctx.addIssue({ code: "custom", path: ["razmer"], message: "причина «нет размера» — а ширина и глубина есть" });
    if (t.prichina === "net_v_nalichii" && t.sostoyanie !== "net_v_nalichii") ctx.addIssue({ code: "custom", path: ["sostoyanie"], message: "причина «нет в наличии» требует состояния «нет в наличии»" });
    if ((t.prichina === "neizvestno_antibot" || t.prichina === "sajt_ne_otvechaet") && t.sostoyanie !== "neizvestno")
      ctx.addIssue({ code: "custom", path: ["sostoyanie"], message: "антибот и сбой сайта — только состояние «неизвестно», не «нет в наличии»" });
  });
export type OtlozhennyjTovar = z.infer<typeof otlozhennyjTovar>;

export const otlozhennyeOtvet = z.object({
  tovary: z.array(otlozhennyjTovar),
  /** Сколько отложено по каждой причине; ключи — все причины, ноль тоже пишем. */
  po_prichinam: z.record(prichinaOtlozheniya, z.number().int()),
});
export type OtlozhennyeOtvet = z.infer<typeof otlozhennyeOtvet>;

/** Собрать ответ из списка: счётчики по причинам считаются здесь, чтобы не расходились со списком. */
export function sobratOtvet(tovary: OtlozhennyjTovar[]): OtlozhennyeOtvet {
  const po_prichinam = Object.fromEntries(PRICHINY_OTLOZHENIYA.map((p) => [p, 0])) as Record<PrichinaOtlozheniya, number>;
  for (const t of tovary) po_prichinam[t.prichina] += 1;
  return otlozhennyeOtvet.parse({ tovary, po_prichinam });
}
