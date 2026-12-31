import { describe, expect, it } from "vitest";
import { availabilityVerdict, catalogAvailability, toScreenNalichie, type CatalogAvailability } from "@/contracts/catalog-availability";

// Z3417 · плана Астры №128: контракт наличия. Главное — «молчание сайта» не путается с «товара нет» (правило владельца: 404 и сбои сайта ≠ нет в наличии).

const T1 = "2026-12-30T10:00:00Z";
const T2 = "2026-12-31T10:00:00Z";
const make = (p: Partial<CatalogAvailability>): CatalogAvailability => ({ state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: null, ...p });

// пять честных состояний: имя → что пишет `stock_truth.reconcile()`
const SOSTOYANIYA: Record<string, CatalogAvailability> = {
  in_stock: make({ state: "in_stock", page_state: "alive", basis: "page", evidence_at: T1, probe_at: T1 }),
  out_of_stock: make({ state: "out_of_stock", page_state: "alive", basis: "none", evidence_at: T1, probe_at: T1 }),
  page_gone: make({ state: "unknown", page_state: "gone", basis: "none", evidence_at: T1, probe_at: T1 }),
  site_silent: make({ state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: T2 }),
  unchecked: make({ state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: null }),
};

describe("catalog-availability · схема и согласованность", () => {
  it("пять состояний проходят схему", () => {
    for (const [imya, a] of Object.entries(SOSTOYANIYA)) expect(catalogAvailability.safeParse(a).success, imya).toBe(true);
  });

  it("«в наличии» по фиду без проверки страницы — можно (фид — тоже основание)", () => {
    expect(catalogAvailability.safeParse(make({ state: "in_stock", basis: "feed" })).success).toBe(true);
  });

  it.each([
    ["«в наличии» с основанием «товара нет и в фиде»", make({ state: "in_stock", basis: "none" }), "basis"],
    ["«в наличии» по странице при неживой странице", make({ state: "in_stock", page_state: "gone", basis: "page", evidence_at: T1 }), "page_state"],
    ["«в наличии» по странице без времени наблюдения", make({ state: "in_stock", page_state: "alive", basis: "page", evidence_at: null }), "evidence_at"],
    ["основание «страница» у не «в наличии»", make({ state: "unknown", basis: "page" }), "basis"],
    ["«нет в наличии» без решающего наблюдения", make({ state: "out_of_stock", basis: "none", evidence_at: null, probe_at: T2 }), "evidence_at"],
    ["попытка раньше решающего наблюдения", make({ state: "out_of_stock", page_state: "alive", basis: "none", evidence_at: T2, probe_at: T1 }), "probe_at"],
  ])("нарушение отвергается: %s", (_имя, a, поле) => {
    const r = catalogAvailability.safeParse(a);
    expect(r.success).toBe(false);
    expect(r.error?.issues.map((i) => i.path[0])).toContain(поле);
  });

  it("неизвестное значение состояния и дата не ISO отвергаются", () => {
    expect(catalogAvailability.safeParse({ ...SOSTOYANIYA.in_stock, state: "maybe" }).success).toBe(false);
    expect(catalogAvailability.safeParse({ ...SOSTOYANIYA.in_stock, evidence_at: "вчера" }).success).toBe(false);
  });
});

describe("catalog-availability · молчание сайта ≠ отсутствие товара", () => {
  it("каждое состояние даёт свой вердикт", () => {
    for (const [imya, a] of Object.entries(SOSTOYANIYA)) expect(availabilityVerdict(a), imya).toBe(imya);
  });

  it("молчание сайта отличается от «нет в наличии» и от «страницы нет»", () => {
    const silent = availabilityVerdict(SOSTOYANIYA.site_silent!);
    expect(silent).toBe("site_silent");
    expect(silent).not.toBe(availabilityVerdict(SOSTOYANIYA.out_of_stock!));
    expect(silent).not.toBe(availabilityVerdict(SOSTOYANIYA.page_gone!));
    expect(silent).not.toBe(availabilityVerdict(SOSTOYANIYA.unchecked!));
  });

  it("на экране «нет» — только когда сайт ответил «нет в наличии»; молчание, 404 и непроверенное — «?»", () => {
    expect(toScreenNalichie(SOSTOYANIYA.in_stock!)).toBe("есть");
    expect(toScreenNalichie(SOSTOYANIYA.out_of_stock!)).toBe("нет");
    expect(toScreenNalichie(SOSTOYANIYA.site_silent!)).toBe("?");
    expect(toScreenNalichie(SOSTOYANIYA.page_gone!)).toBe("?");
    expect(toScreenNalichie(SOSTOYANIYA.unchecked!)).toBe("?");
  });

  it("новая попытка без решающего ответа не превращает «в наличии» в «нет»: решает state, а не probe_at", () => {
    const a = make({ ...SOSTOYANIYA.in_stock, probe_at: T2 });
    expect(catalogAvailability.safeParse(a).success).toBe(true);
    expect(availabilityVerdict(a)).toBe("in_stock");
    expect(toScreenNalichie(a)).toBe("есть");
  });
});
