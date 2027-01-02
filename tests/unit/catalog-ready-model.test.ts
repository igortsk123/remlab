import { describe, expect, it } from "vitest";
import { makeProductId } from "@/contracts/catalog-pipeline";
import type { CatalogAvailability } from "@/contracts/catalog-availability";
import {
  DOPUSK_REQUIRE,
  MODEL_EXCLUSION_REASONS,
  MODEL_REASON_TEXT,
  PRINYATIE,
  dopushchennye,
  kandidatDopuska,
  opisanieDopuska,
  opisatDopusk,
  svodkaPrichin,
  tekstDopuska,
  type ModelExclusionReason,
  type ModelFaktyVhod,
  type OpisanieDopuska,
} from "@/contracts/catalog-ready-model";
import { stadiyaStatus } from "@/contracts/magaziny";
import { replacementAvailability, replacementCandidate, replacementCriteria, replacementExclusionReason } from "@/contracts/product-replacement";

// Z4182 (план Астры №1044): единое описание допуска модели в подбор — готовность, принятие, доступность, версия и причины исключения.
// Правило одно для исходного товара и для замены (поправка владельца TG 2000): модель готовая, принятая и доступная; молчание сайта — не «нет в наличии».

const T = "2026-12-29T16:07:14Z";
const NAL: Record<"in_stock" | "out_of_stock" | "page_gone" | "site_silent" | "unchecked", CatalogAvailability> = {
  in_stock: { state: "in_stock", page_state: "alive", basis: "page", evidence_at: T, probe_at: T },
  out_of_stock: { state: "out_of_stock", page_state: "alive", basis: "page", evidence_at: T, probe_at: T },
  page_gone: { state: "unknown", page_state: "gone", basis: "page", evidence_at: T, probe_at: T },
  site_silent: { state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: T },
  unchecked: { state: "unknown", page_state: "unknown", basis: "none", evidence_at: null, probe_at: null },
};
const VERDIKTY = Object.keys(NAL) as (keyof typeof NAL)[];
const REGIONY = [undefined, true, false] as const;

const fakty = (patch: Partial<ModelFaktyVhod> = {}): ModelFaktyVhod => ({
  magazin_mid: 7, tovar_id: 101, model_versiya: 2, etap_modeli: "ok", prinyatie: "prinyata", nalichie: NAL.in_stock, ...patch,
});

/** Ожидаемые причины — простой таблицей, отдельно от кода контракта. */
function ozhidaemye(etap: string, pr: string, v: keyof typeof NAL, region: boolean | undefined): ModelExclusionReason[] {
  const r: ModelExclusionReason[] = [];
  if (etap !== "ok") r.push("not_ready");
  if (pr !== "prinyata") r.push("not_accepted");
  if (v === "out_of_stock" || v === "page_gone") r.push("unavailable");
  if (v === "site_silent" || v === "unchecked") r.push("availability_unknown");
  if (region === false) r.push("other_region");
  return r;
}

describe("допуск: готова, принята, доступна — и только тогда", () => {
  it("всё в порядке: допущена, причин нет, видны версия, ключ модели и три состояния", () => {
    const o = opisatDopusk(fakty());
    expect(o).toEqual({
      klyuch_tovara: "m7:t101",
      klyuch_modeli: "m7:t101/v2",
      versiya: 2,
      gotovnost: { etap: "ok", gotova: true },
      prinyatie: { status: "prinyata", prinyata: true },
      dostupnost: { verdikt: "in_stock", est: true },
      region_ok: null,
      prichiny: [],
      dopushchena: true,
      podrobnosti: [],
    });
    expect(opisanieDopuska.safeParse(o).success).toBe(true);
  });

  it("по одному нарушению: каждое даёт СВОЮ причину и снимает допуск", () => {
    const cases: [Partial<ModelFaktyVhod>, ModelExclusionReason[]][] = [
      [{ etap_modeli: "zhdet" }, ["not_ready"]],
      [{ etap_modeli: "net" }, ["not_ready"]],
      [{ etap_modeli: "ne_doshel" }, ["not_ready"]],
      [{ etap_modeli: "ne_nuzhno" }, ["not_ready"]],
      [{ prinyatie: "ozhidaet" }, ["not_accepted"]],
      [{ prinyatie: "otklonena" }, ["not_accepted"]],
      [{ nalichie: NAL.out_of_stock }, ["unavailable"]],
      [{ nalichie: NAL.page_gone }, ["unavailable"]],
      [{ nalichie: NAL.site_silent }, ["availability_unknown"]],
      [{ nalichie: NAL.unchecked }, ["availability_unknown"]],
      [{ region_ok: false }, ["other_region"]],
    ];
    for (const [patch, want] of cases) {
      const o = opisatDopusk(fakty(patch));
      expect(o.prichiny, JSON.stringify(patch)).toEqual(want);
      expect(o.dopushchena, JSON.stringify(patch)).toBe(false);
    }
  });

  it("молчание сайта и «не проверяли» — НЕ «нет в наличии»: отдельная причина, разные слова на экране", () => {
    for (const v of ["site_silent", "unchecked"] as const) {
      const o = opisatDopusk(fakty({ nalichie: NAL[v] }));
      expect(o.prichiny).toEqual(["availability_unknown"]);
      expect(o.prichiny).not.toContain("unavailable");
      expect(o.dostupnost).toEqual({ verdikt: v, est: false });
    }
    expect(MODEL_REASON_TEXT.availability_unknown).not.toBe(MODEL_REASON_TEXT.unavailable);
  });

  it("регион: «не продаётся» снимает допуск; «продаётся» и «не передан» не мешают", () => {
    expect(opisatDopusk(fakty({ region_ok: true })).dopushchena).toBe(true);
    expect(opisatDopusk(fakty({ region_ok: true })).region_ok).toBe(true);
    expect(opisatDopusk(fakty()).dopushchena).toBe(true);
    expect(opisatDopusk(fakty({ region_ok: false }))).toMatchObject({ dopushchena: false, region_ok: false, prichiny: ["other_region"] });
  });

  it("несколько бед — видны все, в одном порядке: не готова · не принята · наличие · регион", () => {
    const o = opisatDopusk(fakty({ etap_modeli: "zhdet", prinyatie: "ozhidaet", nalichie: NAL.out_of_stock, region_ok: false, model_versiya: null }));
    expect(o.prichiny).toEqual(["not_ready", "not_accepted", "unavailable", "other_region"]);
    expect(o).toMatchObject({ versiya: null, klyuch_modeli: null, dopushchena: false });
  });

  it("все 225 сочетаний этапа, принятия, наличия и региона: причины как в таблице, допуск ⇔ причин нет, описание целое", () => {
    let n = 0;
    let dopushcheno = 0;
    for (const etap of stadiyaStatus.options) {
      for (const pr of PRINYATIE) {
        for (const v of VERDIKTY) {
          for (const region of REGIONY) {
            const o = opisatDopusk(fakty({ etap_modeli: etap, prinyatie: pr, nalichie: NAL[v], region_ok: region }));
            const want = ozhidaemye(etap, pr, v, region);
            const tag = `${etap}/${pr}/${v}/${String(region)}`;
            expect(o.prichiny, tag).toEqual(want);
            expect(o.dopushchena, tag).toBe(want.length === 0);
            expect(opisanieDopuska.safeParse(o).success, tag).toBe(true);
            n++;
            if (o.dopushchena) dopushcheno++;
          }
        }
      }
    }
    expect(n).toBe(5 * 3 * 5 * 3);
    expect(dopushcheno, "допускается только «этап пройден · принята · в наличии» при регионе «не передан» или «подходит»").toBe(2);
  });
});

describe("версия и ключи: магазин в ключе, версия в ключе", () => {
  it("одноимённые товары разных магазинов различаются; версии одной модели не смешиваются", () => {
    const a = opisatDopusk(fakty({ magazin_mid: 7, tovar_id: 101, model_versiya: 1 }));
    const b = opisatDopusk(fakty({ magazin_mid: 9, tovar_id: 101, model_versiya: 1 }));
    const a2 = opisatDopusk(fakty({ magazin_mid: 7, tovar_id: 101, model_versiya: 2 }));
    expect(a.klyuch_tovara).not.toBe(b.klyuch_tovara);
    expect(a.klyuch_modeli).not.toBe(b.klyuch_modeli);
    expect(a.klyuch_tovara).toBe(a2.klyuch_tovara);
    expect(a.klyuch_modeli).not.toBe(a2.klyuch_modeli);
    expect([a.klyuch_modeli, a2.klyuch_modeli]).toEqual(["m7:t101/v1", "m7:t101/v2"]);
  });

  it("модели нет (версии нет): ключа модели тоже нет, не допущена как «не готова»", () => {
    const o = opisatDopusk(fakty({ model_versiya: null, etap_modeli: "ne_doshel", prinyatie: "ozhidaet" }));
    expect(o).toMatchObject({ versiya: null, klyuch_modeli: null, dopushchena: false });
    expect(o.prichiny).toContain("not_ready");
  });
});

describe("несогласованные данные не превращаются в допуск молча", () => {
  it("этап «Модель» пройден, а версии нет — ошибка данных", () => {
    expect(() => opisatDopusk(fakty({ etap_modeli: "ok", model_versiya: null }))).toThrow();
  });
  it("версия 0, дробная или отрицательная; номера магазина и товара не по форме; лишнее поле — ошибка", () => {
    for (const v of [0, -1, 1.5]) expect(() => opisatDopusk(fakty({ model_versiya: v })), String(v)).toThrow();
    expect(() => opisatDopusk(fakty({ magazin_mid: 0 }))).toThrow();
    expect(() => opisatDopusk(fakty({ tovar_id: -5 }))).toThrow();
    expect(() => opisatDopusk({ ...fakty(), lishnee: 1 } as unknown as ModelFaktyVhod)).toThrow();
  });
  it("наличие, которое само себе противоречит («в наличии» при мёртвой странице), — ошибка; неизвестное принятие и этап — ошибка", () => {
    expect(() => opisatDopusk(fakty({ nalichie: { ...NAL.in_stock, page_state: "gone", basis: "page" } }))).toThrow();
    expect(() => opisatDopusk(fakty({ prinyatie: "vozmozhno" as never }))).toThrow();
    expect(() => opisatDopusk(fakty({ etap_modeli: "gotovo" as never }))).toThrow();
  });
  it("готовое описание проверяется само: допуск при причинах, причина без повода, ключ без версии — не проходят", () => {
    const ok = opisatDopusk(fakty());
    const bad: Partial<OpisanieDopuska>[] = [
      { prichiny: ["not_ready"] },                                               // допущена при причине
      { dopushchena: false },                                                    // не допущена без причины
      { gotovnost: { etap: "zhdet", gotova: true } },                            // «готова» при этапе «в работе»
      { prinyatie: { status: "ozhidaet", prinyata: true } },                     // «принята» при статусе «ждёт»
      { dostupnost: { verdikt: "site_silent", est: true } },                     // «доступна» при молчании
      { prichiny: ["unavailable", "unavailable"], dopushchena: false },          // причина дважды
      { klyuch_modeli: null },                                                   // версия есть, ключа нет
      { region_ok: false },                                                      // регион не подходит, причины нет
    ];
    for (const patch of bad) expect(opisanieDopuska.safeParse({ ...ok, ...patch }).success, JSON.stringify(patch)).toBe(false);
    expect(opisanieDopuska.safeParse({ ...ok, versiya: null, klyuch_modeli: null }).success, "допущенная без версии").toBe(false);
  });
});

describe("подробности каталога: коды видны как есть, неизвестный не прячется", () => {
  it("известные коды — izvesten: true, неизвестный — false и сохраняется; на допуск не влияют", () => {
    const o = opisatDopusk(fakty({ kody_prichin: ["mesh_quarantine", "rep:owner_verdict", " site_blocked:[\"a\"] ", "странный_код"] }));
    expect(o.podrobnosti).toEqual([
      { kod: "mesh_quarantine", izvesten: true },
      { kod: "rep:owner_verdict", izvesten: true },
      { kod: "site_blocked:[\"a\"]", izvesten: true },
      { kod: "странный_код", izvesten: false },
    ]);
    expect(o.dopushchena).toBe(true);
    expect(() => opisatDopusk(fakty({ kody_prichin: [""] }))).toThrow();
  });
});

describe("список для экрана", () => {
  const spisok = (): OpisanieDopuska[] => [
    opisatDopusk(fakty({ tovar_id: 1 })),
    opisatDopusk(fakty({ tovar_id: 2, prinyatie: "ozhidaet" })),
    opisatDopusk(fakty({ tovar_id: 3, nalichie: NAL.site_silent })),
    opisatDopusk(fakty({ tovar_id: 4, etap_modeli: "net", prinyatie: "otklonena" })),
    opisatDopusk(fakty({ tovar_id: 5 })),
    opisatDopusk(fakty({ tovar_id: 6, nalichie: NAL.out_of_stock, region_ok: false })),
  ];
  it("допущенные — только допущенные и в прежнем порядке", () => {
    expect(dopushchennye(spisok()).map((o) => o.klyuch_tovara)).toEqual(["m7:t1", "m7:t5"]);
    expect(dopushchennye([])).toEqual([]);
  });
  it("сводка причин: модель с двумя причинами считается в обеих, нулевых причин нет", () => {
    expect(svodkaPrichin(spisok())).toEqual({ not_accepted: 2, availability_unknown: 1, not_ready: 1, unavailable: 1, other_region: 1 });
    expect(svodkaPrichin([opisatDopusk(fakty())])).toEqual({});
    expect(svodkaPrichin([])).toEqual({});
  });
  it("слова для экрана: у каждой причины свои, без «~»; у допущенной и у отклонённой разные фразы", () => {
    const texts = MODEL_EXCLUSION_REASONS.map((r) => MODEL_REASON_TEXT[r]);
    expect(new Set(texts).size).toBe(MODEL_EXCLUSION_REASONS.length);
    for (const t of texts) {
      expect(t.length).toBeGreaterThan(10);
      expect(t).not.toContain("~");
    }
    expect(tekstDopuska(opisatDopusk(fakty()))).toBe("Допущена в подбор: готова, принята, в наличии");
    expect(tekstDopuska(opisatDopusk(fakty({ etap_modeli: "zhdet", prinyatie: "ozhidaet" })))).toBe(`Не допущена: ${MODEL_REASON_TEXT.not_ready}; ${MODEL_REASON_TEXT.not_accepted}`);
  });
});

describe("одно правило с заменой товара: общий словарь и те же три требования", () => {
  it("причины модели — слова словаря замены; наличие — то же пятизначное словарь; три требования закрыты", () => {
    for (const r of MODEL_EXCLUSION_REASONS) expect(replacementExclusionReason.safeParse(r).success, r).toBe(true);
    expect(MODEL_EXCLUSION_REASONS).toHaveLength(5);
    for (const v of VERDIKTY) expect(replacementAvailability.safeParse(opisatDopusk(fakty({ nalichie: NAL[v] })).dostupnost.verdikt).success, v).toBe(true);
    const criteria = replacementCriteria.safeParse({
      original_product_id: "p1", region: "UK", room_id: "living", role: null, footprint_mm: null, style: null, require: DOPUSK_REQUIRE,
    });
    expect(criteria.success).toBe(true);
    expect(DOPUSK_REQUIRE).toEqual({ accepted: true, ready: true, available: true });
  });
  it("описание превращается в кандидата подбора: допущенный — eligible, остальные — excluded с теми же причинами; версия строкой", () => {
    const pid = makeProductId(7, "80412311");
    const yes = kandidatDopuska(opisatDopusk(fakty()), pid);
    expect(yes).toEqual({ product_id: pid, model_version: "2", availability: "in_stock", decision: "eligible", reasons: [] });
    expect(replacementCandidate.safeParse(yes).success).toBe(true);
    for (const v of VERDIKTY) {
      for (const pr of PRINYATIE) {
        const o = opisatDopusk(fakty({ nalichie: NAL[v], prinyatie: pr, etap_modeli: pr === "otklonena" ? "zhdet" : "ok" }));
        const c = kandidatDopuska(o, pid);
        expect(replacementCandidate.safeParse(c).success, `${v}/${pr}`).toBe(true);
        expect(c.decision).toBe(o.dopushchena ? "eligible" : "excluded");
        expect(c.reasons).toEqual(o.prichiny);
        expect(c.availability).toBe(v);
      }
    }
    expect(kandidatDopuska(opisatDopusk(fakty({ model_versiya: null, etap_modeli: "ne_doshel" })), pid).model_version).toBeNull();
  });
});
