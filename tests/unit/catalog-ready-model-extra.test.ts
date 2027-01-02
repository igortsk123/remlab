import { describe, expect, it } from "vitest";
import type { CatalogAvailability } from "@/contracts/catalog-availability";
import {
  MODEL_EXCLUSION_REASONS,
  MODEL_REASON_TEXT,
  opisatDopusk,
  tekstDopuska,
  type ModelExclusionReason,
  type ModelFaktyVhod,
} from "@/contracts/catalog-ready-model";

// Z4538 (доделка к Z4182, план Астры №1044): слова причин на экране закреплены буква в букву.
// Зачем: у владельца в кабинете молчание магазина («наличие не подтверждено») и ответ «нет в наличии» — разные вещи; тест Z4182 проверял только «слова разные»,
// и подмена фразы молчания на «Нет в наличии» оставалась незамеченной. Слова причин для экрана лежат в `MODEL_REASON_TEXT` самого контракта (коды причин — в `contracts/product-replacement.ts`),
// поэтому ожидаемые фразы здесь записаны дословно: сверять текст со словарём, который сам и сломан, нечем.

const T = "2026-12-29T16:07:14Z";
const NAL: Record<"in_stock" | "out_of_stock" | "page_gone" | "site_silent" | "unchecked", CatalogAvailability> = {
  in_stock: { state: "in_stock", page_state: "alive", basis: "page", evidence_at: T, probe_at: T },
  out_of_stock: { state: "out_of_stock", page_state: "alive", basis: "page", evidence_at: T, probe_at: T },
  page_gone: { state: "unknown", page_state: "gone", basis: "page", evidence_at: T, probe_at: T },
  site_silent: { state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: T },
  unchecked: { state: "unknown", page_state: "unknown", basis: "none", evidence_at: null, probe_at: null },
};

const fakty = (patch: Partial<ModelFaktyVhod> = {}): ModelFaktyVhod => ({
  magazin_mid: 7, tovar_id: 101, model_versiya: 2, etap_modeli: "ok", prinyatie: "prinyata", nalichie: NAL.in_stock, ...patch,
});

/** Дословные фразы причин — как их увидит владелец. */
const FRAZA: Record<ModelExclusionReason, string> = {
  not_ready: "Модель ещё не готова",
  not_accepted: "Модель не принята владельцем",
  unavailable: "Магазин ответил: товара нет в наличии или страницы нет",
  availability_unknown: "Наличие не подтверждено: магазин не ответил (это не «нет в наличии»)",
  other_region: "В регионе квартиры не продаётся",
};
const PREFIKS = "Не допущена: ";
const DOPUSHCHENA = "Допущена в подбор: готова, принята, в наличии";

describe("слова причин закреплены буква в букву", () => {
  it("словарь: у каждой причины ровно своя фраза, лишних причин нет", () => {
    expect(Object.keys(MODEL_REASON_TEXT).sort()).toEqual([...MODEL_EXCLUSION_REASONS].sort());
    for (const r of MODEL_EXCLUSION_REASONS) expect(MODEL_REASON_TEXT[r], r).toBe(FRAZA[r]);
  });

  it("«наличие не подтверждено» — это молчание магазина: в фразе нет утверждения «нет в наличии» без отрицания, слова «это не «нет в наличии»» на месте", () => {
    const t = MODEL_REASON_TEXT.availability_unknown;
    expect(t).toBe("Наличие не подтверждено: магазин не ответил (это не «нет в наличии»)");
    expect(t.startsWith("Наличие не подтверждено")).toBe(true);
    expect(t).toContain("магазин не ответил");
    expect(t).toContain("(это не «нет в наличии»)");
    // единственное «нет в наличии» — внутри отрицания
    expect(t.split("нет в наличии")).toHaveLength(2);
    expect(t.replace("(это не «нет в наличии»)", "")).not.toContain("нет в наличии");
    expect(t.toLowerCase().startsWith("нет в наличии")).toBe(false);
  });

  it("«нет в наличии» — ответ магазина: фраза начинается со слов «Магазин ответил», называет оба случая (товара нет, страницы нет) и не говорит «не подтверждено»", () => {
    const t = MODEL_REASON_TEXT.unavailable;
    expect(t).toBe("Магазин ответил: товара нет в наличии или страницы нет");
    expect(t.startsWith("Магазин ответил")).toBe(true);
    expect(t).toContain("товара нет в наличии");
    expect(t).toContain("страницы нет");
    expect(t).not.toContain("не подтверждено");
    expect(t).not.toContain("не ответил");
  });

  it("две фразы про наличие не совпадают и не содержат друг друга", () => {
    const a = MODEL_REASON_TEXT.availability_unknown;
    const b = MODEL_REASON_TEXT.unavailable;
    expect(a).not.toBe(b);
    expect(a.includes(b)).toBe(false);
    expect(b.includes(a)).toBe(false);
    expect(a).not.toBe("Нет в наличии");
    expect(b).not.toBe("Нет в наличии");
  });
});

describe("на экране причина по наличию называется своими словами и не путается", () => {
  it("молчание сайта и «не проверяли» → ровно фраза «Наличие не подтверждено…», и никогда фраза про ответ магазина", () => {
    for (const v of ["site_silent", "unchecked"] as const) {
      const o = opisatDopusk(fakty({ nalichie: NAL[v] }));
      expect(o.dostupnost.verdikt, v).toBe(v);
      expect(o.prichiny.map((r) => MODEL_REASON_TEXT[r]), v).toEqual([FRAZA.availability_unknown]);
      expect(tekstDopuska(o), v).toBe(PREFIKS + FRAZA.availability_unknown);
      expect(tekstDopuska(o), v).not.toContain(FRAZA.unavailable);
      expect(tekstDopuska(o), v).not.toContain("Магазин ответил");
    }
  });

  it("магазин ответил «нет» и страницы нет → ровно фраза «Магазин ответил…», и никогда фраза про молчание", () => {
    for (const v of ["out_of_stock", "page_gone"] as const) {
      const o = opisatDopusk(fakty({ nalichie: NAL[v] }));
      expect(o.dostupnost.verdikt, v).toBe(v === "out_of_stock" ? "out_of_stock" : "page_gone");
      expect(o.prichiny.map((r) => MODEL_REASON_TEXT[r]), v).toEqual([FRAZA.unavailable]);
      expect(tekstDopuska(o), v).toBe(PREFIKS + FRAZA.unavailable);
      expect(tekstDopuska(o), v).not.toContain(FRAZA.availability_unknown);
      expect(tekstDopuska(o), v).not.toContain("Наличие не подтверждено");
    }
  });

  it("допущенная модель: своя фраза, без слов о причинах", () => {
    const t = tekstDopuska(opisatDopusk(fakty()));
    expect(t).toBe(DOPUSHCHENA);
    expect(t).not.toContain("Не допущена");
    for (const r of MODEL_EXCLUSION_REASONS) expect(t).not.toContain(FRAZA[r]);
  });

  it("по одной причине: текст экрана = «Не допущена: » + своя фраза, для каждой из пяти", () => {
    const cases: [Partial<ModelFaktyVhod>, ModelExclusionReason][] = [
      [{ etap_modeli: "zhdet" }, "not_ready"],
      [{ prinyatie: "otklonena" }, "not_accepted"],
      [{ nalichie: NAL.out_of_stock }, "unavailable"],
      [{ nalichie: NAL.site_silent }, "availability_unknown"],
      [{ region_ok: false }, "other_region"],
    ];
    for (const [patch, r] of cases) {
      expect(tekstDopuska(opisatDopusk(fakty(patch))), r).toBe(PREFIKS + FRAZA[r]);
    }
  });

  it("несколько причин — через «; » в порядке: не готова · не принята · наличие · регион; фразы наличия те же дословные", () => {
    const silent = opisatDopusk(fakty({ etap_modeli: "net", prinyatie: "ozhidaet", nalichie: NAL.unchecked, region_ok: false, model_versiya: null }));
    expect(tekstDopuska(silent)).toBe(
      `${PREFIKS}${FRAZA.not_ready}; ${FRAZA.not_accepted}; ${FRAZA.availability_unknown}; ${FRAZA.other_region}`,
    );
    const gone = opisatDopusk(fakty({ etap_modeli: "net", prinyatie: "ozhidaet", nalichie: NAL.page_gone, region_ok: false, model_versiya: null }));
    expect(tekstDopuska(gone)).toBe(
      `${PREFIKS}${FRAZA.not_ready}; ${FRAZA.not_accepted}; ${FRAZA.unavailable}; ${FRAZA.other_region}`,
    );
  });
});
