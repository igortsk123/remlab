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
  { test: starts("mesh_quarantine"), fraza: "вырезка не прошла" },
];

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
