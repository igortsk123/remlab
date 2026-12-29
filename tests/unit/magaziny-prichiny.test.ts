import { describe, expect, it } from "vitest";
import { frazaPrichiny, prichinaKratko, prichinyPoryadkom } from "@/lib/admin/magaziny/prichiny";
import { csvCell, svezhestOf } from "@/lib/admin/magaziny/view";

// Справочник причин и мелкие чистые функции экрана «Товары» (Z177-n59a).

describe("справочник причин (c3, § 1)", () => {
  it.each([
    ["orientation_review_pending", "ждёт поворота"],
    ["rep:orientation_review_pending", "ждёт поворота"],
    ["passport_dim_missing:w", "нет размера в паспорте"],
    ["family_passport_dim_missing:h", "нет размера в паспорте"],
    ["catalog_dims_missing", "нет габаритов"],
    ["family_colour_mismatch:A→B", "цвет не совпал"],
    ["appearance_unverified", "вид не проверен"],
    ["product_mesh_rejected", "забракована"],
    ["rep:revision_owner_reject", "забракована"],
    ["rep:owner_verdict:redo", "забракована"],
    ["mesh_quarantine:cut", "вырезка не прошла"],
  ])("%s → %s", (kod, fraza) => expect(frazaPrichiny(kod)).toBe(fraza));

  it("неизвестный код показываем как есть, не прячем; похожее начало — не совпадение", () => {
    expect(frazaPrichiny("новый_код")).toBe("причина: новый_код");
    expect(frazaPrichiny("catalog_dims_missing_x")).toBe("причина: catalog_dims_missing_x");
  });

  it("порядок — по справочнику, а не по базе; повтор кода один раз; «+N» считает разные фразы", () => {
    expect(prichinyPoryadkom(["mesh_quarantine:cut", "catalog_dims_missing", "mesh_quarantine:cut"]).map((x) => x.kod)).toEqual(["catalog_dims_missing", "mesh_quarantine:cut"]);
    expect(prichinaKratko([])).toBeNull();
    expect(prichinaKratko(["passport_dim_missing:w", "passport_dim_missing:d", "family_passport_dim_missing:h"])).toBe("нет размера в паспорте");
    expect(prichinaKratko(["mesh_quarantine:cut", "appearance_unverified"])).toBe("вид не проверен +1");
  });
});

describe("csvCell", () => {
  it("кавычки удваиваем, «;» и переносы — в кавычки, формулы Excel обезвреживаем, числа и пустое — как есть", () => {
    expect(csvCell('Диван "Лето"; 3-местный')).toBe('"Диван ""Лето""; 3-местный"');
    expect(csvCell("=HYPERLINK(1)")).toBe("'=HYPERLINK(1)");
    expect(csvCell("+7 900")).toBe("'+7 900");
    expect(csvCell("-1")).toBe("'-1");
    expect(csvCell("@a")).toBe("'@a");
    expect(csvCell(-5)).toBe("-5");
    expect(csvCell(null)).toBe("");
  });
});

describe("svezhestOf", () => {
  const snap = (f: string | null, t: string | null) => ({ fidy: f ? { snyat: f, fidy: [] } : null, tovary: t ? { snyat: t, tovary: [], poId: new Map(), bad: 0 } : null });
  const now = Date.parse("2026-12-29T12:00:00Z");
  it("граница: фиды 3 ч, товары 30 ч; нет одного из снимков — устарел; мусор вместо даты — устарел", () => {
    expect(svezhestOf(snap("2026-12-29T09:00:00Z", "2026-12-28T06:00:00Z"), now).ustarel).toBe(false);
    expect(svezhestOf(snap("2026-12-29T08:59:59Z", "2026-12-28T06:00:00Z"), now).ustarel).toBe(true);
    expect(svezhestOf(snap("2026-12-29T09:00:00Z", "2026-12-28T05:59:59Z"), now).ustarel).toBe(true);
    expect(svezhestOf(snap("2026-12-29T11:00:00Z", null), now).ustarel).toBe(true);
    expect(svezhestOf(snap("давно", "2026-12-29T11:00:00Z"), now).ustarel).toBe(true);
  });
});
