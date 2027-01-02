// Единое описание допуска модели в подбор (план Астры №1044, раздел «Связь с конвейером», дополнение 1041–1048, задача Z4182).
// Зачем: владелец в кабинете видит у каждой модели одно и то же — готова ли она, принята ли, доступен ли товар, какая это версия и, если не допущена, по какой причине.
// Правило допуска одно и то же для исходного товара и для замены (поправка владельца TG 2000; №1017/1018/1044/1052): модель ГОТОВАЯ, ПРИНЯТАЯ владельцем и ДОСТУПНАЯ.
// Слов здесь своих нет — один ответственный на слово: причины и три требования — `contracts/product-replacement.ts`, наличие — `contracts/catalog-availability.ts`
// (молчание сайта ≠ «нет в наличии»), этап «Модель» — `contracts/magaziny.ts`, ключи товара и версии модели (магазин всегда в ключе) — `contracts/catalog-plan-binding.ts`.
// Кабинет только ПОКАЗЫВАЕТ допуск: факты приходят от №2 (модель, принятие), №7 (товар, наличие, регион); подбор и генерацию делают другие направления
// (№2 3D, №5 /try, №7 товары), второго алгоритма подбора здесь нет — только сведение уже известных фактов по правилу допуска.
// Чистые данные и функции: без базы, сети, времени и денег (подбор и замена планировку не списывают).

import { z } from "zod";
import { catalogAvailability, availabilityVerdict } from "@/contracts/catalog-availability";
import { klyuchModeli, klyuchTovara } from "@/contracts/catalog-plan-binding";
import { parseReasonCode } from "@/contracts/catalog-pipeline";
import { stadiyaStatus } from "@/contracts/magaziny";
import { replacementAvailability, type ReplacementCandidate, type ReplacementExclusionReason } from "@/contracts/product-replacement";

/** Три требования допуска — те же, что `replacementCriteria.require`: ослабить нельзя ни для замены, ни для исходного товара. */
export const DOPUSK_REQUIRE = { accepted: true, ready: true, available: true } as const;

/** Какие причины бывают у МОДЕЛИ (остальные слова словаря замены — про стиль, размеры, расстановку — решает №5 и здесь не участвуют). Тип сверяет список со словарём замены. */
export const MODEL_EXCLUSION_REASONS = ["not_ready", "not_accepted", "unavailable", "availability_unknown", "other_region"] as const satisfies readonly ReplacementExclusionReason[];
export type ModelExclusionReason = (typeof MODEL_EXCLUSION_REASONS)[number];
export const modelExclusionReason = z.enum(MODEL_EXCLUSION_REASONS);

/** Принятие модели владельцем: принята · ждёт решения · отклонена. Допускает только «принята». */
export const PRINYATIE = ["prinyata", "ozhidaet", "otklonena"] as const;
export const prinyatie = z.enum(PRINYATIE);
export type Prinyatie = z.infer<typeof prinyatie>;

const id = z.number().int().positive();

// ── Что известно о модели (вход) ─────────────────────────────────────────────

/** Факты о модели одного товара. Не выводятся здесь, а приходят готовыми от тех, кто за них отвечает (№2 модель и принятие, №7 товар и наличие).
 *  `model_versiya` — версия ТЕКУЩЕЙ модели товара (с 1), `null` — модели нет. `etap_modeli` — состояние этапа «Модель» (`ok` — собрана). `region_ok` — продаётся в регионе квартиры:
 *  не передан — регион здесь не проверяется (его проверяют №7 и №5), `false` — не продаётся. `kody_prichin` — коды причин каталога как есть (для показа подробностей, на допуск не влияют). */
export const modelFaktyVhod = z
  .object({
    magazin_mid: id,
    tovar_id: id,
    model_versiya: z.number().int().min(1).nullable(),
    etap_modeli: stadiyaStatus,
    prinyatie,
    nalichie: catalogAvailability,
    region_ok: z.boolean().optional(),
    kody_prichin: z.array(z.string().trim().min(1)).default([]),
  })
  .strict()
  .superRefine((f, ctx) => {
    if (f.etap_modeli === "ok" && f.model_versiya === null) ctx.addIssue({ code: "custom", message: "модель собрана, а версии нет: показать нечего", path: ["model_versiya"] });
  });
export type ModelFaktyVhod = z.input<typeof modelFaktyVhod>;

// ── Описание допуска (выход) ─────────────────────────────────────────────────

/** Код причины каталога в подробностях: `izvesten: false` — такого кода мы не знаем (экран напишет «причина: <код>», а не спрячет его). */
export const podrobnost = z.object({ kod: z.string().min(1), izvesten: z.boolean() }).strict();

export const opisanieDopuska = z
  .object({
    klyuch_tovara: z.string().min(1),
    /** Ключ версии модели (магазин и версия внутри); `null` — модели нет. */
    klyuch_modeli: z.string().min(1).nullable(),
    versiya: z.number().int().min(1).nullable(),
    gotovnost: z.object({ etap: stadiyaStatus, gotova: z.boolean() }).strict(),
    prinyatie: z.object({ status: prinyatie, prinyata: z.boolean() }).strict(),
    dostupnost: z.object({ verdikt: replacementAvailability, est: z.boolean() }).strict(),
    region_ok: z.boolean().nullable(),
    prichiny: z.array(modelExclusionReason),
    dopushchena: z.boolean(),
    podrobnosti: z.array(podrobnost),
  })
  .strict()
  .superRefine((o, ctx) => {
    const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
    const has = (r: ModelExclusionReason) => o.prichiny.includes(r);
    if (new Set(o.prichiny).size !== o.prichiny.length) bad("одна причина дважды", "prichiny");
    if (o.gotovnost.gotova !== (o.gotovnost.etap === "ok")) bad("готова ⇔ этап «Модель» пройден", "gotovnost");
    if (o.prinyatie.prinyata !== (o.prinyatie.status === "prinyata")) bad("принята ⇔ статус «принята»", "prinyatie");
    if (o.dostupnost.est !== (o.dostupnost.verdikt === "in_stock")) bad("доступна ⇔ сайт подтвердил наличие", "dostupnost");
    if (has("not_ready") !== !o.gotovnost.gotova) bad("«не готова» ⇔ модель не готова", "prichiny");
    if (has("not_accepted") !== !o.prinyatie.prinyata) bad("«не принята» ⇔ модель не принята", "prichiny");
    if (has("unavailable") !== (o.dostupnost.verdikt === "out_of_stock" || o.dostupnost.verdikt === "page_gone")) bad("«нет в наличии» ⇔ сайт ответил «нет» или «страницы нет»", "prichiny");
    if (has("availability_unknown") !== (o.dostupnost.verdikt === "site_silent" || o.dostupnost.verdikt === "unchecked")) bad("«наличие не известно» ⇔ сайт молчит или не проверяли", "prichiny");
    if (has("other_region") !== (o.region_ok === false)) bad("«другой регион» ⇔ регион не подходит", "prichiny");
    if (o.dopushchena !== (o.prichiny.length === 0)) bad("допущена ⇔ причин исключения нет", "dopushchena");
    if ((o.klyuch_modeli === null) !== (o.versiya === null)) bad("ключ модели и версия — либо оба есть, либо оба нет", "klyuch_modeli");
    if (o.dopushchena && o.versiya === null) bad("допущенная модель без версии: подбору её нечем показать", "versiya");
  });
export type OpisanieDopuska = z.infer<typeof opisanieDopuska>;

/** Свести факты о модели в описание допуска. Нарушение формы или несогласованность фактов — исключение zod (молча «допустить» нельзя).
 *  Причины идут в одном порядке: не готова · не принята · наличие · регион; у модели с двумя бедами видны обе. */
export function opisatDopusk(vhod: ModelFaktyVhod): OpisanieDopuska {
  const f = modelFaktyVhod.parse(vhod);
  const tovar = { magazin_mid: f.magazin_mid, tovar_id: f.tovar_id };
  const verdikt = availabilityVerdict(f.nalichie);
  const gotova = f.etap_modeli === "ok";
  const prinyata = f.prinyatie === "prinyata";
  const prichiny: ModelExclusionReason[] = [];
  if (!gotova) prichiny.push("not_ready");
  if (!prinyata) prichiny.push("not_accepted");
  if (verdikt === "out_of_stock" || verdikt === "page_gone") prichiny.push("unavailable");
  else if (verdikt === "site_silent" || verdikt === "unchecked") prichiny.push("availability_unknown");
  if (f.region_ok === false) prichiny.push("other_region");
  return {
    klyuch_tovara: klyuchTovara(tovar),
    klyuch_modeli: f.model_versiya === null ? null : klyuchModeli(tovar, f.model_versiya),
    versiya: f.model_versiya,
    gotovnost: { etap: f.etap_modeli, gotova },
    prinyatie: { status: f.prinyatie, prinyata },
    dostupnost: { verdikt, est: verdikt === "in_stock" },
    region_ok: f.region_ok ?? null,
    prichiny,
    dopushchena: prichiny.length === 0,
    podrobnosti: f.kody_prichin.map((kod) => ({ kod, izvesten: parseReasonCode(kod).kind !== "unknown" })),
  };
}

// ── Для экрана ───────────────────────────────────────────────────────────────

/** Только допущенные, в прежнем порядке. */
export function dopushchennye(spisok: readonly OpisanieDopuska[]): OpisanieDopuska[] {
  return spisok.filter((o) => o.dopushchena);
}

/** Сколько моделей не допущено по каждой причине (модель с двумя причинами считается в обеих); нулевые причины не выводятся. */
export function svodkaPrichin(spisok: readonly OpisanieDopuska[]): Partial<Record<ModelExclusionReason, number>> {
  const out: Partial<Record<ModelExclusionReason, number>> = {};
  for (const o of spisok) for (const r of o.prichiny) out[r] = (out[r] ?? 0) + 1;
  return out;
}

/** Человеческие слова причин (без терминов; «молчание сайта» не подписано как «нет в наличии»). */
export const MODEL_REASON_TEXT: Readonly<Record<ModelExclusionReason, string>> = {
  not_ready: "Модель ещё не готова",
  not_accepted: "Модель не принята владельцем",
  unavailable: "Магазин ответил: товара нет в наличии или страницы нет",
  availability_unknown: "Наличие не подтверждено: магазин не ответил (это не «нет в наличии»)",
  other_region: "В регионе квартиры не продаётся",
};

export function tekstDopuska(o: OpisanieDopuska): string {
  return o.dopushchena ? "Допущена в подбор: готова, принята, в наличии" : `Не допущена: ${o.prichiny.map((r) => MODEL_REASON_TEXT[r]).join("; ")}`;
}

/** То же описание в виде кандидата подбора замены (`replacementCandidate`): допущенный — `eligible`, остальные — `excluded` с теми же причинами.
 *  Выбрать (`chosen`) может только №5 — здесь выбора нет. `productId` — номер товара в формате подбора. */
export function kandidatDopuska(o: OpisanieDopuska, productId: string): ReplacementCandidate {
  return {
    product_id: productId,
    model_version: o.versiya === null ? null : String(o.versiya),
    availability: o.dostupnost.verdikt,
    decision: o.dopushchena ? "eligible" : "excluded",
    reasons: [...o.prichiny],
  };
}
