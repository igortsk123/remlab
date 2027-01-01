// Единые названия этапов, причин, номеров товара и запуска для связи кабинета с конвейером каталога (план Астры №1001, T-20261228-z177/astra-konveyer-0101, § 2).
// Один ответственный за файл (правило плана): здесь названия и разбор номеров; кабинет только показывает и отправляет разрешённые команды —
// размеры, стиль и приём моделей определяют другие направления (№2, №5, №7), не кабинет.
// Ничего нового не придумано: этапы и их состояния берутся из `contracts/magaziny.ts` (STADII, stadiyaStatus), коды причин — те, что уже знают
// `lib/admin/magaziny/prichiny.ts` (справочник привязки и этапы ведомости); расхождение ловит `tests/unit/catalog-pipeline.test.ts`.
// Чистые функции: ни базы, ни сети, ни часов.

import { z } from "zod";
import { STADII, stadiyaStatus, type Stadiya, type StadiyaStatus } from "@/contracts/magaziny";

// ── Этапы пути товара в 3D ───────────────────────────────────────────────────

/** Пять этапов по порядку конвейера (тот же список, что в карточке товара: `tovar.put3d`). */
export const PIPELINE_STAGES = STADII;
export type PipelineStage = Stadiya;

/** Подпись этапа, как в макете «Путь в 3D: 1 Выбор · 2 Загрузка · 3 Габариты · 4 Стили · 5 Модель». */
export const STAGE_TITLES: Readonly<Record<PipelineStage, string>> = {
  vybor: "Выбор",
  zagruzka: "Загрузка",
  gabarity: "Габариты",
  stili: "Стили",
  model: "Модель",
};

/** Состояние этапа — то же, что в карточке товара (`stadiyaStatus`). */
export const stageStatus = stadiyaStatus;
export type StageStatus = StadiyaStatus;

/** Подпись состояния этапа, как в легенде макета: ✓ прошёл · ✕ не прошёл · ⏳ в работе · ○ не дошёл · — не нужна. */
export const STAGE_STATUS_TITLES: Readonly<Record<StageStatus, string>> = {
  ok: "прошёл",
  net: "не прошёл",
  zhdet: "в работе",
  ne_doshel: "не дошёл",
  ne_nuzhno: "не нужна",
};

/** Номер этапа в пути, с единицы (1 Выбор … 5 Модель). */
export function stageNumber(stage: PipelineStage): number {
  return PIPELINE_STAGES.indexOf(stage) + 1;
}

/** Следующий этап пути; у последнего («Модель») следующего нет. */
export function nextStage(stage: PipelineStage): PipelineStage | null {
  return PIPELINE_STAGES[PIPELINE_STAGES.indexOf(stage) + 1] ?? null;
}

/** Предыдущий этап пути; у первого («Выбор») предыдущего нет. Нужен событию «номер предыдущего этапа» (план №1002). */
export function previousStage(stage: PipelineStage): PipelineStage | null {
  const i = PIPELINE_STAGES.indexOf(stage);
  return i > 0 ? (PIPELINE_STAGES[i - 1] ?? null) : null;
}

/** Этап a раньше этапа b по порядку конвейера. */
export function isStageBefore(a: PipelineStage, b: PipelineStage): boolean {
  return PIPELINE_STAGES.indexOf(a) < PIPELINE_STAGES.indexOf(b);
}

/** Этап ведомости, от 1 до 10 (`tovarKarta.etap`); другой номер — не этап ведомости. */
export const LEDGER_STAGE_MIN = 1;
export const LEDGER_STAGE_MAX = 10;
export const ledgerStage = z.number().int().min(LEDGER_STAGE_MIN).max(LEDGER_STAGE_MAX);

// ── Причины ──────────────────────────────────────────────────────────────────

/**
 * Коды привязки модели к товару (`offer_asset_binding.reasons`) и в каком виде справочник причин их знает:
 * `plain` — только как есть, `both` — как есть и с приставкой `rep:` (запись отчёта), `rep` — только с приставкой. У любого бывает хвост `:<подробность>`.
 */
export const BINDING_REASON_FORMS = {
  orientation_review_pending: "both",
  passport_dim_missing: "plain",
  family_passport_dim_missing: "plain",
  catalog_dims_missing: "plain",
  family_colour_mismatch: "plain",
  appearance_unverified: "plain",
  product_mesh_rejected: "both",
  revision_owner_reject: "rep",
  owner_verdict: "rep",
  mesh_quarantine: "both",
  mesh_color_mismatch: "plain",
} as const satisfies Record<string, "plain" | "both" | "rep">;

export type BindingReasonCode = keyof typeof BINDING_REASON_FORMS;
export const BINDING_REASON_CODES = Object.keys(BINDING_REASON_FORMS) as BindingReasonCode[];

/** Коды этапов ведомости (`vedomost.classify`) и огрехов готового товара. */
export const LEDGER_REASON_CODES = [
  "feed_archived",
  "feed_missing",
  "feed_unknown",
  "card_no_role",
  "card_no_photo_url",
  "card_no_price",
  "enrichment_stale",
  "enrichment_pending",
  "enrichment_none",
  "dims_missing",
  "stock_out",
  "stock_unconfirmed",
  "photo_not_cut",
  "photo_not_assessed",
  "photo_too_small",
  "photo_photo_too_small",
  "photo_collage",
  "photo_tiny_object",
  "photo_bad_cutout",
  "photo_other",
  "model_rejected",
  "model_quarantine",
  "model_stale",
  "model_queued",
  "model_wanted",
  "model_not_queued",
  "mesh_not_required",
  "site_not_published",
  "site_not_bound",
  "on_site",
  "color_not_tracked",
] as const;

/** Составной код «модель не допущена на сайт»: `site_blocked:["a","b"]` — хвост это JSON-список кодов допуска. */
export const SITE_BLOCKED = "site_blocked";

export type ReasonKind = "binding" | "ledger" | "site_blocked" | "unknown";

export type ReasonCode = {
  /** Код как пришёл (без пробелов по краям). */
  raw: string;
  /** Код без приставки `rep:` и без хвоста. */
  base: string;
  /** Была приставка `rep:`. */
  report: boolean;
  /** Хвост после первого `:` (у `site_blocked` — JSON-список), иначе `null`. */
  detail: string | null;
  kind: ReasonKind;
};

const LEDGER = new Set<string>(LEDGER_REASON_CODES);

function isBindingCode(base: string): base is BindingReasonCode {
  return Object.hasOwn(BINDING_REASON_FORMS, base);
}

/** Разбор кода причины. Неизвестный код не прячем: `kind: "unknown"`, `raw` и `base` сохраняются (экран напишет «причина: <код>»). */
export function parseReasonCode(raw: string): ReasonCode {
  const code = raw.trim();
  const report = code.startsWith("rep:");
  const rest = report ? code.slice(4) : code;
  const cut = rest.indexOf(":");
  const base = cut < 0 ? rest : rest.slice(0, cut);
  const detail = cut < 0 ? null : rest.slice(cut + 1);
  let kind: ReasonKind = "unknown";
  if (isBindingCode(base)) {
    const form: "plain" | "both" | "rep" = BINDING_REASON_FORMS[base];
    if (form === "both" || (form === "rep" ? report : !report)) kind = "binding";
  } else if (!report && base === SITE_BLOCKED) kind = "site_blocked";
  else if (!report && LEDGER.has(base)) kind = "ledger";
  return { raw: code, base, report, detail, kind };
}

/** Коды допуска из `site_blocked:[…]`: только список строк, иначе `null` (другой код, нет хвоста, битый список). */
export function siteBlockedCodes(raw: string): string[] | null {
  const r = parseReasonCode(raw);
  if (r.kind !== "site_blocked" || r.detail === null) return null;
  try {
    const v: unknown = JSON.parse(r.detail);
    return Array.isArray(v) && v.every((x) => typeof x === "string") ? (v as string[]) : null;
  } catch {
    return null;
  }
}

// ── Номера товара, фида и запуска ────────────────────────────────────────────

/** Номер товара: `<mid>_<внешний номер>` — он же id модели на сайте (`tovar.id`). `mid` — целое больше нуля, внешний номер не пустой, без пробелов и `/`. */
export const productId = z.string().regex(/^[1-9][0-9]*_[^\s/]+$/, "номер товара: <mid>_<внешний номер>");

export type ParsedProductId = { mid: number; externalId: string };

export function makeProductId(mid: number, externalId: string): string {
  if (!Number.isSafeInteger(mid) || mid <= 0) throw new Error("mid: целое больше нуля");
  const id = `${mid}_${externalId}`;
  if (!productId.safeParse(id).success) throw new Error("externalId: не пустой, без пробелов и «/»");
  return id;
}

/** Делит номер товара по ПЕРВОМУ «_» (внешний номер может содержать «_»); негодный номер — `null`. */
export function parseProductId(id: string): ParsedProductId | null {
  if (!productId.safeParse(id).success) return null;
  const cut = id.indexOf("_");
  return { mid: Number(id.slice(0, cut)), externalId: id.slice(cut + 1) };
}

/** Номер фида: `<mid>-<номер>`; сейчас у магазина один фид — `<mid>-1` (`fid.id`). */
export const feedId = z.string().regex(/^[1-9][0-9]*-[1-9][0-9]*$/, "номер фида: <mid>-<номер>");

export function parseFeedId(id: string): { mid: number; n: number } | null {
  if (!feedId.safeParse(id).success) return null;
  const cut = id.indexOf("-");
  return { mid: Number(id.slice(0, cut)), n: Number(id.slice(cut + 1)) };
}

/** Номер запуска конвейера: запись прогона `generation_runs.seq` (= `trial_jobs.trace_seq`, `traceRunId`, команда `/trace N`): целое больше нуля. */
export const runSeq = z.number().int().positive();
export type RunSeq = z.infer<typeof runSeq>;
