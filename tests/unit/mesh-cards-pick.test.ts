import { describe, expect, it } from "vitest";
import { ALL_SECTION } from "@/lib/mesh-audit/cards-types";
import { pickFilter, pickSection } from "@/lib/mesh-audit/repo-cards";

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
