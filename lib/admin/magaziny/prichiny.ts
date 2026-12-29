// Справочник «код причины модели → короткая фраза» (`offer_asset_binding.reasons`) для экрана «Товары» (Z177-n59a).
// Источник — черновик c3 (`T-20261229-z195/tovary-stadii-c3.md` § 1, по 3 163 blocked); порядок строк = порядок показа: первая причина + «+N».
// Неизвестный код не прячем: «причина: <код>».

type Rule = { test: (kod: string) => boolean; fraza: string };

const starts = (...p: string[]) => (k: string) => p.some((x) => k === x || k.startsWith(`${x}:`));

export const PRICHINY: readonly Rule[] = [
  { test: starts("orientation_review_pending", "rep:orientation_review_pending"), fraza: "ждёт поворота" },
  { test: starts("passport_dim_missing", "family_passport_dim_missing"), fraza: "нет размера в паспорте" },
  { test: starts("catalog_dims_missing"), fraza: "нет габаритов" },
  { test: starts("family_colour_mismatch"), fraza: "цвет не совпал" },
  { test: starts("appearance_unverified"), fraza: "вид не проверен" },
  { test: starts("product_mesh_rejected", "rep:product_mesh_rejected", "rep:revision_owner_reject", "rep:owner_verdict"), fraza: "забракована" },
  { test: starts("mesh_quarantine", "rep:mesh_quarantine"), fraza: "вырезка не прошла" },
  { test: starts("mesh_color_mismatch"), fraza: "цвет не совпал" },
];

/** Коды этапов ведомости (`vedomost.classify`, a5 § 2) и огрехов готового → слово. Неизвестный код — «причина: <код>». */
const VEDOMOST: Record<string, string> = {
  feed_archived: "в архиве",
  feed_missing: "пропал из фида",
  feed_unknown: "нет в фиде",
  card_no_role: "нет типа",
  card_no_photo_url: "нет фото",
  card_no_price: "нет цены",
  enrichment_stale: "описание устарело",
  enrichment_pending: "ждёт описания",
  enrichment_none: "ждёт описания",
  dims_missing: "нет габаритов",
  stock_out: "нет в наличии",
  stock_unconfirmed: "наличие не проверено",
  photo_not_cut: "ждёт вырезки",
  photo_not_assessed: "ждёт оценки фото",
  photo_too_small: "фото мелкое",
  photo_photo_too_small: "фото мелкое",
  photo_collage: "на фото коллаж",
  photo_tiny_object: "предмет мелкий",
  photo_bad_cutout: "плохая вырезка",
  photo_other: "фото не годится",
  model_rejected: "модель забракована",
  model_quarantine: "модель на карантине",
  model_stale: "модель устарела",
  model_queued: "в очереди на модель",
  model_wanted: "ждёт заказа модели",
  model_not_queued: "модели ещё нет",
  mesh_not_required: "модель не нужна",
  site_not_published: "не опубликована",
  site_not_bound: "не привязана к сайту",
  on_site: "на сайте",
  color_not_tracked: "цвет не ведётся",
};

export const frazaVedomosti = (kod: string): string => VEDOMOST[kod] ?? `причина: ${kod}`;

/** Коды допуска из кода этапа ведомости «site_blocked:["a", "b"]»; другой код или битый список — null. */
export function kodyDopuska(kod: string): string[] | null {
  const p = "site_blocked:";
  if (!kod.startsWith(p)) return null;
  try {
    const v: unknown = JSON.parse(kod.slice(p.length));
    return Array.isArray(v) && v.every((x) => typeof x === "string") ? (v as string[]) : null;
  } catch {
    return null;
  }
}

export function frazaPrichiny(kod: string): string {
  const r = PRICHINY.find((x) => x.test(kod));
  return r ? r.fraza : `причина: ${kod}`;
}

/** Порядок важности кода (индекс правила; неизвестные — в конец), чтобы «первая причина» не зависела от порядка в базе. */
const rank = (kod: string): number => {
  const i = PRICHINY.findIndex((x) => x.test(kod));
  return i < 0 ? PRICHINY.length : i;
};

/** Все причины: коды как есть, по порядку справочника, без повторов кода. */
export function prichinyPoryadkom(kody: readonly string[]): { kod: string; fraza: string }[] {
  const uniq = [...new Set(kody)];
  return uniq
    .map((kod, i) => ({ kod, fraza: frazaPrichiny(kod), i }))
    .sort((a, b) => rank(a.kod) - rank(b.kod) || a.i - b.i)
    .map(({ kod, fraza }) => ({ kod, fraza }));
}

/** Короткая причина для списка: первая фраза + «+N» (N — сколько ещё РАЗНЫХ фраз). Нет кодов — null. */
export function prichinaKratko(kody: readonly string[]): string | null {
  const fr = [...new Set(prichinyPoryadkom(kody).map((x) => x.fraza))];
  if (fr.length === 0) return null;
  return fr.length === 1 ? fr[0]! : `${fr[0]} +${fr.length - 1}`;
}
