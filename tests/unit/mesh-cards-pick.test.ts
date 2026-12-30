import { describe, expect, it } from "vitest";
import { ALL_SECTION } from "@/lib/mesh-audit/cards-types";
import { legacyToken, pickFilter, pickSection } from "@/lib/mesh-audit/repo-cards";
import { batchOfPage, pagesOfBatch } from "@/lib/mesh-audit/rules";

// Z177-q33: выбор раздела и фильтра из адреса — чистые правила (БД не нужна). Те же, что у /lab/mesh-check, плюс «все товары».
const counts = [{ key: "divan" }, { key: "kashpo" }];

describe("Z177-q33: pickSection / pickFilter", () => {
  it("известный раздел с карточками и «все товары» — как просили", () => {
    expect(pickSection("kashpo", counts, "divan")).toBe("kashpo");
    expect(pickSection(ALL_SECTION, counts, "divan")).toBe(ALL_SECTION);
    expect(pickSection(ALL_SECTION, [], undefined)).toBe(ALL_SECTION);
  });
  it("неизвестный, пустой раздел и мусор — первый раздел с непроверенными (\"продолжить с места\")", () => {
    expect(pickSection("nope", counts, "kashpo")).toBe("kashpo");
    expect(pickSection("vaza", counts, "kashpo")).toBe("kashpo"); // раздел есть в таблице, но карточек нет — не открываем пустой
    expect(pickSection(undefined, counts, "kashpo")).toBe("kashpo");
    expect(pickSection("", counts, undefined)).toBe("divan"); // база пуста — запасной раздел, не падение
  });
  it("фильтр: all / todo / bad, всё остальное — all", () => {
    expect(["all", "todo", "bad"].map(pickFilter)).toEqual(["all", "todo", "bad"]);
    expect([undefined, "", "TODO", "ok", "x"].map(pickFilter)).toEqual(["all", "all", "all", "all", "all"]);
  });
});

describe("Z177-q33: legacyToken — старая партия только у сплошного списка без фильтра", () => {
  const p1 = pagesOfBatch(1)[0];
  const p2 = pagesOfBatch(2)[0];
  const legacy = new Map([[batchOfPage(p1), "tok-1"], [batchOfPage(p2), "tok-2"]]);
  it("«все товары» без фильтра — партия по номеру страницы", () => {
    expect(legacyToken(ALL_SECTION, "all", p1, legacy)).toBe("tok-1");
    expect(legacyToken(ALL_SECTION, "all", p2, legacy)).toBe("tok-2");
    expect(legacyToken(ALL_SECTION, "all", p1, new Map())).toBeUndefined();
  });
  it("«все товары» с фильтром «непроверенные» / «брак» — партии нет (номер страницы не номер партии)", () => {
    expect(legacyToken(ALL_SECTION, "todo", p1, legacy)).toBeUndefined();
    expect(legacyToken(ALL_SECTION, "bad", p2, legacy)).toBeUndefined();
  });
  it("обычный раздел — партии нет в любом фильтре", () => {
    for (const f of ["all", "todo", "bad"] as const) expect(legacyToken("divan", f, p1, legacy)).toBeUndefined();
  });
});
