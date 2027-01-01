import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { availabilityVerdict, catalogAvailability, toScreenNalichie, toScreenOsnovanie, type CatalogAvailability } from "@/contracts/catalog-availability";
import { nalichie, tovarKarta } from "@/contracts/magaziny";

// Z3417 · плана Астры №128: контракт наличия. Главное — «молчание сайта» не путается с «товара нет» (правило владельца: 404 и сбои сайта ≠ нет в наличии).
// Круг 2 (вердикт r4): строки теста — ровно те, что пишет `stock_truth.reconcile()` и что лежат в `products` (dev-БД, read-only выборка 31.12, 50 463 строки),
// а не выдуманные: прежний контракт отвергал «нет в наличии» и «страницы нет» с основанием `page`.

const T1 = "2026-12-30T10:00:00Z";
const T2 = "2026-12-31T10:00:00Z";
const make = (p: Partial<CatalogAvailability>): CatalogAvailability => ({ state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: null, ...p });

/** Все 8 сочетаний полей, какие есть в `products` (число — сколько строк): `availability_state / page_state / availability_basis`, есть ли решающее наблюдение и попытка. */
const REALNYE: { imya: string; n: number; row: CatalogAvailability; verdict: string }[] = [
  { imya: "фид без проверок", n: 18359, row: make({}), verdict: "unchecked" },
  { imya: "в наличии по странице", n: 15899, row: make({ state: "in_stock", page_state: "alive", basis: "page", evidence_at: T1, probe_at: T1 }), verdict: "in_stock" },
  { imya: "нет и в фиде, не проверяли", n: 6180, row: make({ basis: "none" }), verdict: "unchecked" },
  { imya: "нет в наличии по странице", n: 4931, row: make({ state: "out_of_stock", page_state: "alive", basis: "page", evidence_at: T1, probe_at: T1 }), verdict: "out_of_stock" },
  { imya: "страницы нет (404)", n: 4602, row: make({ page_state: "gone", basis: "page", evidence_at: T1, probe_at: T1 }), verdict: "page_gone" },
  { imya: "фид, были попытки без решения", n: 266, row: make({ probe_at: T2 }), verdict: "site_silent" },
  { imya: "нет в фиде, были попытки без решения", n: 161, row: make({ basis: "none", probe_at: T2 }), verdict: "site_silent" },
  { imya: "нет в фиде, старое наблюдение по прежней ссылке", n: 65, row: make({ basis: "none", evidence_at: T1, probe_at: T2 }), verdict: "site_silent" },
];

describe("catalog-availability · реальные строки reconcile() проходят схему", () => {
  it.each(REALNYE.map((r) => [r.imya, r.n, r.row] as const))("строка «%s» (%i в products) принимается", (_имя, _n, row) => {
    const r = catalogAvailability.safeParse(row);
    expect(r.success, JSON.stringify(r.error?.issues.map((i) => i.message))).toBe(true);
  });

  it("выборка products покрыта целиком: 8 сочетаний, в сумме 50 463 строки", () => {
    expect(REALNYE).toHaveLength(8);
    expect(REALNYE.reduce((s, r) => s + r.n, 0)).toBe(50463);
  });

  it("строки рецензента r4 (приёмка Z3417): «нет в наличии» и «страницы нет» с основанием page", () => {
    expect(catalogAvailability.safeParse({ state: "out_of_stock", page_state: "alive", basis: "page", evidence_at: T1, probe_at: T1 }).success).toBe(true);
    const gone = catalogAvailability.safeParse({ state: "unknown", page_state: "gone", basis: "page", evidence_at: T1, probe_at: T1 });
    expect(gone.success).toBe(true);
    if (gone.success) expect(availabilityVerdict(gone.data)).toBe("page_gone");
  });

  it("у страницы со статусом, но без принятого наблюдения (evidence_at нет) — принимается: reconcile такое допускает", () => {
    expect(catalogAvailability.safeParse(make({ state: "in_stock", page_state: "alive", basis: "page" })).success).toBe(true);
    expect(catalogAvailability.safeParse(make({ state: "out_of_stock", page_state: "alive", basis: "page", probe_at: T1 })).success).toBe(true);
  });

  it("код `stock_truth.py` всё ещё пишет то, на чём стоят правила контракта (защита от расхождения)", () => {
    const py = readFileSync("tools/scout/stock_truth.py", "utf8");
    expect(py).toContain("BASIS_SQL = \"\"\"case when c.page_verdict in ('alive','oos','gone') then 'page'");
    expect(py).toContain("when c.feed_active and c.program_ok then 'feed' else 'none' end");
    expect(py).toContain("case when c.page_verdict = 'alive' then 'in_stock'");
    expect(py).toContain("when c.page_verdict = 'oos' then 'out_of_stock'");
    expect(py).toContain("case when c.page_verdict in ('alive','oos') then 'alive'");
    expect(py).toContain("when c.page_verdict = 'gone' then 'gone' else 'unknown' end as page_state");
  });
});

describe("catalog-availability · нарушения отвергаются", () => {
  it.each([
    ["«в наличии» по фиду, страница не проверена (reconcile так не пишет)", make({ state: "in_stock", page_state: "unknown", basis: "feed" }), "state"],
    ["«в наличии» при странице «нет»", make({ state: "in_stock", page_state: "gone", basis: "page", evidence_at: T1 }), "state"],
    ["«нет в наличии» при неизвестной странице", make({ state: "out_of_stock", page_state: "unknown", basis: "feed", evidence_at: T1 }), "state"],
    ["страница жива, а состояние не решено", make({ state: "unknown", page_state: "alive", basis: "page", evidence_at: T1 }), "state"],
    ["основание «страница» при неизвестной странице", make({ page_state: "unknown", basis: "page" }), "basis"],
    ["основание «фид» при решении по странице", make({ state: "in_stock", page_state: "alive", basis: "feed", evidence_at: T1 }), "basis"],
    ["основание «нет» при странице «нет»", make({ page_state: "gone", basis: "none", evidence_at: T1 }), "basis"],
    ["попытка раньше решающего наблюдения", make({ state: "out_of_stock", page_state: "alive", basis: "page", evidence_at: T2, probe_at: T1 }), "probe_at"],
  ])("%s", (_имя, a, поле) => {
    const r = catalogAvailability.safeParse(a);
    expect(r.success).toBe(false);
    expect(r.error?.issues.map((i) => i.path[0])).toContain(поле);
  });

  it("неизвестное значение состояния и дата не ISO отвергаются", () => {
    expect(catalogAvailability.safeParse({ ...REALNYE[1]!.row, state: "maybe" }).success).toBe(false);
    expect(catalogAvailability.safeParse({ ...REALNYE[1]!.row, evidence_at: "вчера" }).success).toBe(false);
  });
});

describe("catalog-availability · молчание сайта ≠ отсутствие товара", () => {
  it("каждая реальная строка даёт свой вердикт", () => {
    for (const r of REALNYE) expect(availabilityVerdict(r.row), r.imya).toBe(r.verdict);
  });

  it("молчание сайта отличается от «нет в наличии», от «страницы нет» и от «не проверяли»", () => {
    const by = (v: string) => REALNYE.find((r) => r.verdict === v)!.row;
    const silent = availabilityVerdict(by("site_silent"));
    expect(silent).toBe("site_silent");
    for (const other of ["out_of_stock", "page_gone", "unchecked", "in_stock"]) expect(silent).not.toBe(availabilityVerdict(by(other)));
  });

  it("на экране «нет» — только когда сайт ответил «нет в наличии»; молчание, 404 и непроверенное — «?»", () => {
    const got = Object.fromEntries(REALNYE.map((r) => [r.verdict, toScreenNalichie(r.row)]));
    expect(got).toEqual({ in_stock: "есть", out_of_stock: "нет", page_gone: "?", site_silent: "?", unchecked: "?" });
  });

  it("новая попытка без решающего ответа не превращает «в наличии» в «нет»: решает state, а не probe_at", () => {
    const a = make({ ...REALNYE[1]!.row, probe_at: T2 });
    expect(catalogAvailability.safeParse(a).success).toBe(true);
    expect(availabilityVerdict(a)).toBe("in_stock");
    expect(toScreenNalichie(a)).toBe("есть");
  });
});

describe("catalog-availability · связь со словарём экрана (contracts/magaziny.ts)", () => {
  it("значения «есть/нет/?» — ровно из `nalichie` экрана", () => {
    const vse = new Set(REALNYE.map((r) => toScreenNalichie(r.row)));
    for (const v of vse) expect(nalichie.options).toContain(v);
  });

  it("основание: страница → kartochka, фид → fid, иначе → net; все три есть в `nalichie_svedeniya.osnovanie` карточки", () => {
    const got = REALNYE.map((r) => toScreenOsnovanie(r.row));
    expect(new Set(got)).toEqual(new Set(["kartochka", "fid", "net"]));
    expect(toScreenOsnovanie(make({ basis: "page", page_state: "gone" }))).toBe("kartochka");
    expect(toScreenOsnovanie(make({ basis: "feed" }))).toBe("fid");
    expect(toScreenOsnovanie(make({ basis: "none" }))).toBe("net");
    const dopustimye = tovarKarta.shape.nalichie_svedeniya.shape.osnovanie.options;
    for (const v of got) expect(dopustimye).toContain(v);
  });
});
