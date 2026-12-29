import { describe, expect, it } from "vitest";
import { frazaPrichiny, frazaVedomosti, kodyDopuska, prichinaKratko, prichinyPoryadkom } from "@/lib/admin/magaziny/prichiny";
import { toIso } from "@/lib/admin/magaziny/snimok";
import { csvCell, svezhestOf } from "@/lib/admin/magaziny/view";

// Справочник причин и мелкие чистые функции экрана «Товары» (Z177-n59a).

describe("справочник причин допуска (c3, § 1)", () => {
  it.each([
    ["orientation_review_pending", "ждёт поворота"],
    ["rep:orientation_review_pending", "ждёт поворота"],
    ["passport_dim_missing:w", "нет размера в паспорте"],
    ["family_passport_dim_missing:h", "нет размера в паспорте"],
    ["catalog_dims_missing", "нет габаритов"],
    ["family_colour_mismatch:A→B", "цвет не совпал"],
    ["mesh_color_mismatch", "цвет не совпал"],
    ["appearance_unverified", "вид не проверен"],
    ["product_mesh_rejected", "забракована"],
    ["rep:revision_owner_reject", "забракована"],
    ["rep:owner_verdict:redo", "забракована"],
    ["mesh_quarantine:cut", "вырезка не прошла"],
    ["rep:mesh_quarantine", "вырезка не прошла"],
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

describe("коды ведомости и огрехи", () => {
  it.each([
    ["feed_archived", "в архиве"],
    ["feed_missing", "пропал из фида"],
    ["stock_out", "нет в наличии"],
    ["dims_missing", "нет габаритов"],
    ["photo_not_assessed", "ждёт оценки фото"],
    ["photo_photo_too_small", "фото мелкое"],
    ["model_queued", "в очереди на модель"],
    ["model_not_queued", "модели ещё нет"],
    ["site_not_bound", "не привязана к сайту"],
    ["fresh_code", "причина: fresh_code"],
  ])("%s → %s", (kod, fraza) => expect(frazaVedomosti(kod)).toBe(fraza));

  it("коды допуска из site_blocked:[…]; другой код или битый список — null", () => {
    expect(kodyDopuska('site_blocked:["a", "b:c"]')).toEqual(["a", "b:c"]);
    expect(kodyDopuska("site_blocked:[]")).toEqual([]);
    expect(kodyDopuska("site_blocked:{")).toBeNull();
    expect(kodyDopuska("site_blocked:[1]")).toBeNull();
    expect(kodyDopuska("on_site")).toBeNull();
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

describe("toIso", () => {
  it("время базы → ISO UTC; только дата; со смещением; мусор — null", () => {
    expect(toIso("2026-12-28 13:13:09.936177+00")).toBe("2026-12-28T13:13:09.936Z");
    expect(toIso("2026-12-29 11:38:39.23822+00")).toBe("2026-12-29T11:38:39.238Z");
    expect(toIso("2026-12-29T16:07:14+00:00")).toBe("2026-12-29T16:07:14.000Z");
    expect(toIso("2026-12-29 18:00:00+02")).toBe("2026-12-29T16:00:00.000Z");
    expect(toIso("2026-12-29")).toBe("2026-12-29T00:00:00.000Z");
    expect(toIso("2026-12-30T10:40+00:00")).toBe("2026-12-30T10:40:00.000Z");
    for (const bad of ["давно", "", null, undefined, "2026-13-45 99:00:00"]) expect(toIso(bad)).toBeNull();
  });
});

describe("svezhestOf", () => {
  const now = Date.parse("2026-12-29T12:00:00Z");
  it("граница: фиды 3 ч, товары 26 ч; нет снимка — устарел; мусор вместо даты — устарел", () => {
    expect(svezhestOf("2026-12-29T09:00:00Z", "2026-12-28T10:00:00Z", now).ustarel).toBe(false);
    expect(svezhestOf("2026-12-29T08:59:59Z", "2026-12-28T10:00:00Z", now).ustarel).toBe(true);
    expect(svezhestOf("2026-12-29T09:00:00Z", "2026-12-28T09:59:59Z", now).ustarel).toBe(true);
    expect(svezhestOf("2026-12-29T11:00:00Z", null, now).ustarel).toBe(true);
    expect(svezhestOf("давно", "2026-12-29T11:00:00Z", now).ustarel).toBe(true);
    expect(svezhestOf(null, undefined, now).ustarel).toBe(true);
  });
  it("список магазинов товаров не читал (undefined) — в «устарел» они не входят, в ответе null", () => {
    expect(svezhestOf("2026-12-29T11:00:00Z", undefined, now)).toEqual({
      fidy: "2026-12-29T11:00:00.000Z", tovary: null, fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false,
    });
  });
});
