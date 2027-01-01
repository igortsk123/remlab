import { describe, expect, it } from "vitest";

import { companyId, managerId, staffId } from "@/contracts/lk-send-binding";
import type { LinkOwner } from "@/lib/usage/link-owner";
import { relationOf, scopeLinks, totalsOf, type LinkRow, type ScopeViewer } from "@/lib/usage/link-scope";

// План Астры №088: модель собственных ссылок и отдела. Приёмка: ФЛАГ ОТДЕЛА ВЛИЯЕТ И НА СТРОКИ, И НА ИТОГОВЫЕ ЧИСЛА.

const ME = { staffId: "42", companyId: "partner-1", managerId: "mgr-7" };
const viewer = (view_dept: boolean, over: Partial<ScopeViewer> = {}): ScopeViewer => ({ ...ME, flags: { view_dept }, ...over });

const staffOwner = (st: string, c: string): LinkOwner => ({
  ok: true,
  author: { kind: "staff", staffId: staffId.parse(st), companyId: companyId.parse(c) },
  recipient: { kind: "company", companyId: companyId.parse(c) },
  warnings: [],
});
const managerOwner = (m: string, c: string): LinkOwner => ({
  ok: true,
  author: { kind: "manager", managerId: managerId.parse(m), companyId: companyId.parse(c) },
  recipient: { kind: "company", companyId: companyId.parse(c) },
  warnings: [],
});
const personOwner = (p: string): LinkOwner => ({ ok: true, author: { kind: "person", personId: p }, recipient: { kind: "person", personId: p }, warnings: [] });
const noOwner: LinkOwner = { ok: true, author: { kind: "unknown" }, recipient: { kind: "none" }, warnings: [] };
const unknownAuthorInCompany = (c: string): LinkOwner => ({ ok: true, author: { kind: "unknown" }, recipient: { kind: "company", companyId: companyId.parse(c) }, warnings: [] });

const row = (id: string, owner: LinkOwner, visits: number, picks = 0, shopClicks = 0, outcome: string | null = null): LinkRow => ({ id, owner, metrics: { visits, picks, shopClicks }, outcome });

// Набор: 2 своих, 3 коллег по компании (разные авторы), 1 чужая компания, 1 личная, 1 без владельца.
const ALL: LinkRow[] = [
  row("own-a", staffOwner("42", "partner-1"), 10, 4, 2, "won"),
  row("own-b", staffOwner("42", "partner-1"), 5, 1, 0),
  row("mate-a", staffOwner("43", "partner-1"), 100, 40, 20, "won"),
  row("mate-b", staffOwner("44", "partner-1"), 50, 20, 10, "lost"),
  row("mate-c", unknownAuthorInCompany("partner-1"), 7, 0, 0),
  row("other-company", staffOwner("43", "partner-2"), 1000, 400, 200, "won"),
  row("person", personOwner("person-9"), 2000, 0, 0),
  row("nobody", noOwner, 3000, 0, 0),
];
const ids = (rs: { id: string }[]) => rs.map((r) => r.id);

describe("флаг отдела меняет и строки, и итоги", () => {
  it("без флага: только свои строки, итоги — по ним одним", () => {
    const r = scopeLinks(viewer(false), ALL);
    expect(r.scope).toBe("own");
    expect(ids(r.rows)).toEqual(["own-a", "own-b"]);
    expect(r.totals).toEqual({ links: 2, visits: 15, picks: 5, shopClicks: 2, byOutcome: { won: 1 }, noOutcome: 1 });
  });

  it("с флагом: свои и коллеги по компании, итоги — по всем этим строкам", () => {
    const r = scopeLinks(viewer(true), ALL);
    expect(r.scope).toBe("team");
    expect(ids(r.rows)).toEqual(["own-a", "own-b", "mate-a", "mate-b", "mate-c"]);
    expect(r.totals).toEqual({ links: 5, visits: 172, picks: 65, shopClicks: 32, byOutcome: { won: 2, lost: 1 }, noOutcome: 2 });
  });

  it("флаг меняет строки и итоги вместе: у включённого больше и строк, и каждого числа; выключенные итоги — не всё подряд", () => {
    const off = scopeLinks(viewer(false), ALL);
    const on = scopeLinks(viewer(true), ALL);
    expect(on.rows.length).toBeGreaterThan(off.rows.length);
    expect(on.totals.links).toBeGreaterThan(off.totals.links);
    expect(on.totals.visits).toBeGreaterThan(off.totals.visits);
    expect(on.totals.shopClicks).toBeGreaterThan(off.totals.shopClicks);
    expect(off.totals.visits).toBeLessThan(totalsOf(ALL).visits); // итоги без флага не равны «сумме по всем ссылкам»
  });

  it("итоги всегда равны сумме показанных строк, при любом флаге", () => {
    for (const flag of [false, true]) {
      const r = scopeLinks(viewer(flag), ALL);
      expect(r.totals).toEqual(totalsOf(r.rows));
    }
  });

  it("порядок входа сохраняется", () => {
    const shuffled = ["mate-c", "own-a", "mate-b", "own-b", "mate-a"].map((id) => ALL.find((r) => r.id === id)!);
    expect(ids(scopeLinks(viewer(true), shuffled).rows)).toEqual(["mate-c", "own-a", "mate-b", "own-b", "mate-a"]);
  });
});

describe("чужое не видно ни с каким флагом", () => {
  it("другая компания, личная ссылка человека, ссылка без владельца — нет даже у менеджера с флагом, и в итогах их цифр нет", () => {
    const r = scopeLinks(viewer(true), ALL);
    for (const hidden of ["other-company", "person", "nobody"]) expect(ids(r.rows)).not.toContain(hidden);
    expect(r.totals.visits).toBeLessThan(1000); // ни 1000 (чужая компания), ни 2000 (личная), ни 3000 (без владельца) в итог не попали
  });

  it("тот же номер сотрудника в другой компании — не «своя» ссылка и не ссылка отдела", () => {
    const sameNumberElsewhere = staffOwner("42", "partner-2");
    expect(relationOf(viewer(true), sameNumberElsewhere)).toBeNull();
    expect(relationOf(viewer(false), sameNumberElsewhere)).toBeNull();
  });

  it("ссылка, чей автор — сотрудник этой компании, но получатель отчёта — другая компания, не видна", () => {
    const o: LinkOwner = { ...staffOwner("42", "partner-1"), recipient: { kind: "company", companyId: companyId.parse("partner-2") } } as LinkOwner;
    expect(relationOf(viewer(true), o)).toBeNull();
  });

  it("ошибочное описание владельца (ok: false) не видно никому", () => {
    expect(relationOf(viewer(true), { ok: false, reason: "both_owners" })).toBeNull();
  });
});

describe("своя ссылка: сотрудник или менеджер старой отправки", () => {
  it("автор — этот сотрудник: своя", () => {
    expect(relationOf(viewer(false), staffOwner("42", "partner-1"))).toBe("own");
  });

  it("автор — менеджер старой отправки с тем же номером менеджера в той же компании: своя (без флага тоже)", () => {
    expect(relationOf(viewer(false), managerOwner("mgr-7", "partner-1"))).toBe("own");
  });

  it("менеджер с другим номером — не своя: без флага не видна, с флагом — отдела", () => {
    expect(relationOf(viewer(false), managerOwner("mgr-8", "partner-1"))).toBeNull();
    expect(relationOf(viewer(true), managerOwner("mgr-8", "partner-1"))).toBe("team");
  });

  it("у зрителя нет записи менеджера: ссылки менеджера по номеру не совпадают ни с чем", () => {
    expect(relationOf(viewer(false, { managerId: null }), managerOwner("mgr-7", "partner-1"))).toBeNull();
  });

  it("номер менеджера, совпавший с номером сотрудника цифрами, своей ссылкой не делает (номера разные)", () => {
    // менеджер с id «42» и сотрудник 42 — разные люди; зритель — сотрудник 42 без записи менеджера
    expect(relationOf(viewer(false, { managerId: null }), managerOwner("42", "partner-1"))).toBeNull();
  });

  it("менеджер с тем же номером в ДРУГОЙ компании — не своя", () => {
    expect(relationOf(viewer(true), managerOwner("mgr-7", "partner-2"))).toBeNull();
  });

  it("ссылка без известного автора в этой компании: без флага не видна, с флагом — отдела (не своя)", () => {
    expect(relationOf(viewer(false), unknownAuthorInCompany("partner-1"))).toBeNull();
    expect(relationOf(viewer(true), unknownAuthorInCompany("partner-1"))).toBe("team");
  });
});

describe("зритель из другой компании: всё считается от его компании, а не от первой попавшейся", () => {
  const v2 = viewer(false, { companyId: "partner-2", staffId: "43", managerId: null });
  it("его собственная ссылка в его компании — своя; сотрудник 43 из partner-1 (тот же номер, другая компания) — не его", () => {
    expect(relationOf(v2, staffOwner("43", "partner-2"))).toBe("own");
    expect(relationOf(v2, staffOwner("43", "partner-1"))).toBeNull();
  });

  it("список зрителя из partner-2 содержит только ссылки partner-2, итоги — по ним", () => {
    const r = scopeLinks(v2, ALL);
    expect(ids(r.rows)).toEqual(["other-company"]);
    expect(r.totals.visits).toBe(1000);
    const withFlag = scopeLinks({ ...v2, flags: { view_dept: true } }, ALL);
    expect(ids(withFlag.rows)).toEqual(["other-company"]);
  });
});

describe("исход: менять можно только у своей ссылки", () => {
  it("у ссылок отдела canOutcome = false, у своих = true (с флагом и без)", () => {
    for (const flag of [false, true]) {
      for (const r of scopeLinks(viewer(flag), ALL).rows) expect(r.canOutcome).toBe(r.relation === "own");
    }
    const withFlag = scopeLinks(viewer(true), ALL).rows;
    expect(withFlag.filter((r) => r.canOutcome).map((r) => r.id)).toEqual(["own-a", "own-b"]);
    expect(withFlag.filter((r) => r.relation === "team").every((r) => !r.canOutcome)).toBe(true);
  });
});

describe("итоги: честные числа", () => {
  it("переход в магазин — не покупка: исход «куплено» считается только по отметке, а не по переходам", () => {
    const r = totalsOf([row("a", staffOwner("42", "partner-1"), 3, 2, 9, null), row("b", staffOwner("42", "partner-1"), 1, 1, 1, "won")]);
    expect(r.shopClicks).toBe(10);
    expect(r.byOutcome).toEqual({ won: 1 });
    expect(r.noOutcome).toBe(1);
  });

  it("пустой список: нули, а не пропуски", () => {
    expect(totalsOf([])).toEqual({ links: 0, visits: 0, picks: 0, shopClicks: 0, byOutcome: {}, noOutcome: 0 });
    expect(scopeLinks(viewer(true), [])).toEqual({ scope: "team", rows: [], totals: totalsOf([]) });
  });

  it("у менеджера с флагом, но без единой своей ссылки, видны коллеги и итоги только по ним", () => {
    const r = scopeLinks(viewer(true, { staffId: "999", managerId: null }), ALL);
    expect(ids(r.rows)).toEqual(["own-a", "own-b", "mate-a", "mate-b", "mate-c"]);
    expect(r.rows.every((x) => x.relation === "team" && !x.canOutcome)).toBe(true);
    expect(r.totals.links).toBe(5);
  });

  it("входной список не меняется", () => {
    const before = JSON.stringify(ALL);
    scopeLinks(viewer(true), ALL);
    expect(JSON.stringify(ALL)).toBe(before);
  });
});

// Доработка по вердикту r18 (круг 1).
describe("ссылка без единого посещения — такая же ссылка", () => {
  const fresh = row("fresh", staffOwner("42", "partner-1"), 0, 0, 0, null);   // создана, по ней ещё никто не ходил
  const freshMate = row("fresh-mate", staffOwner("43", "partner-1"), 0, 0, 0, null);

  it("входит в строки и считается в «ссылок» и «без отметки» (нули не выбрасывают ссылку)", () => {
    const r = scopeLinks(viewer(false), [fresh]);
    expect(ids(r.rows)).toEqual(["fresh"]);
    expect(r.totals).toEqual({ links: 1, visits: 0, picks: 0, shopClicks: 0, byOutcome: {}, noOutcome: 1 });
  });

  it("ссылка коллеги с нулями: без флага не видна, с флагом входит и в строки, и в «ссылок»/«без отметки»", () => {
    expect(ids(scopeLinks(viewer(false), [freshMate]).rows)).toEqual([]);
    const r = scopeLinks(viewer(true), [fresh, freshMate, ...ALL.slice(0, 2)]);
    expect(ids(r.rows)).toEqual(["fresh", "fresh-mate", "own-a", "own-b"]);
    expect(r.totals).toEqual({ links: 4, visits: 15, picks: 5, shopClicks: 2, byOutcome: { won: 1 }, noOutcome: 3 });
  });

  it("ссылка с нулями и с исходом — в своём исходе, а не в «без отметки»", () => {
    const won = row("won0", staffOwner("42", "partner-1"), 0, 0, 0, "won");
    expect(totalsOf([won])).toEqual({ links: 1, visits: 0, picks: 0, shopClicks: 0, byOutcome: { won: 1 }, noOutcome: 0 });
  });
});

describe("«свой» менеджер или сотрудник из ДРУГОЙ компании не становится своим, даже если получатель отчёта — компания зрителя", () => {
  // автор записан в partner-2, а отчёт уходит в partner-1 (перенос ссылки между компаниями): принадлежность «автор» проверяется по компании автора отдельно от получателя
  const crossManager: LinkOwner = { ...managerOwner("mgr-7", "partner-2"), recipient: { kind: "company", companyId: companyId.parse("partner-1") } } as LinkOwner;
  const crossStaff: LinkOwner = { ...staffOwner("42", "partner-2"), recipient: { kind: "company", companyId: companyId.parse("partner-1") } } as LinkOwner;

  it("менеджер с тем же номером, но из другой компании: не своя — без флага не видна, с флагом только отдела", () => {
    expect(relationOf(viewer(false), crossManager)).toBeNull();
    expect(relationOf(viewer(true), crossManager)).toBe("team");
  });

  it("сотрудник с тем же номером из другой компании: не своя — без флага не видна, с флагом только отдела", () => {
    expect(relationOf(viewer(false), crossStaff)).toBeNull();
    expect(relationOf(viewer(true), crossStaff)).toBe("team");
  });

  it("исход такой ссылки менять нельзя, а в итоги она входит только с флагом", () => {
    const rows = [row("cross-m", crossManager, 6, 3, 1, null), row("cross-s", crossStaff, 4, 2, 0, null)];
    expect(scopeLinks(viewer(false), rows).rows).toEqual([]);
    const on = scopeLinks(viewer(true), rows);
    expect(on.rows.map((r) => [r.id, r.relation, r.canOutcome])).toEqual([["cross-m", "team", false], ["cross-s", "team", false]]);
    expect(on.totals.visits).toBe(10);
  });
});
