import { describe, expect, it } from "vitest";
import {
  MANAGER_ALL_PERMS, MANAGER_BASE_PERMS, MANAGER_NEVER_PERMS, linkAccess, linkScopeOf, managerCan, managerMatrix, managerMatrixOf, managerPerms,
} from "@/contracts/lk-manager";
import { PERMS } from "@/lib/access/roles";

// Z3408 (план Астры № 058): матрица менеджера по продажам. Права записаны литералами — добавить менеджеру право можно только осознанно, правя и тест.
const OWN = { view_dept: false };
const DEPT = { view_dept: true };

describe("матрица менеджера (№ 058)", () => {
  it("собственные ссылки и отдел различаются только одним правом", () => {
    expect(managerPerms(OWN)).toEqual(["links.view.own", "links.create", "links.outcome.own"]);
    expect(managerPerms(DEPT)).toEqual(["links.view.own", "links.create", "links.outcome.own", "links.view.team"]);
    expect(linkScopeOf(OWN)).toBe("own");
    expect(linkScopeOf(DEPT)).toBe("team");
    expect(managerCan(OWN, "links.view.team")).toBe(false);
    expect(managerCan(DEPT, "links.view.team")).toBe(true);
  });

  it("финансовых прав нет ни с каким флагом", () => {
    for (const f of [OWN, DEPT]) {
      for (const p of ["finance.view", "finance.invoice", "balance.can_generate", "commission.view", "incentive.manage"]) expect([p, managerCan(f, p)]).toEqual([p, false]);
    }
  });

  it("ни одно из нынешних прав кабинета (lib/access/roles.ts) менеджеру не дано", () => {
    for (const f of [OWN, DEPT]) expect(managerPerms(f).filter((p) => (PERMS as readonly string[]).includes(p))).toEqual([]);
    // и всё нынешнее есть в списке «никогда»: появится новое право в PERMS — тест напомнит решить, нужно ли оно менеджеру
    expect([...PERMS].filter((p) => !(MANAGER_NEVER_PERMS as readonly string[]).includes(p))).toEqual([]);
  });

  it("список «никогда» не пересекается с правами менеджера", () => {
    expect(MANAGER_NEVER_PERMS.filter((p) => (MANAGER_ALL_PERMS as readonly string[]).includes(p))).toEqual([]);
    expect([...MANAGER_ALL_PERMS]).toEqual([...MANAGER_BASE_PERMS, "links.view.team"]);
  });

  it("исход меняется только у своей ссылки, даже когда отдел виден", () => {
    const mine = { managerId: 7 }, other = { managerId: 8 }, orphan = { managerId: null };
    expect(linkAccess(OWN, 7, mine)).toEqual({ view: true, outcome: true });
    expect(linkAccess(OWN, 7, other)).toEqual({ view: false, outcome: false });
    expect(linkAccess(DEPT, 7, other)).toEqual({ view: true, outcome: false });
    expect(linkAccess(DEPT, 7, orphan)).toEqual({ view: true, outcome: false });
    expect(linkAccess(OWN, 7, orphan)).toEqual({ view: false, outcome: false });
  });

  it("описание матрицы: роль manager, флаг и права совпадают; лишнее право схема отклоняет", () => {
    expect(managerMatrixOf(DEPT)).toEqual({ role: "manager", view_dept: true, perms: [...managerPerms(DEPT)] });
    expect(managerMatrixOf(OWN).perms).not.toContain("links.view.team");
    expect(managerMatrix.safeParse({ role: "manager", view_dept: false, perms: ["finance.view"] }).success).toBe(false);
    expect(managerMatrix.safeParse({ role: "accountant", view_dept: false, perms: [] }).success).toBe(false);
  });

  it("незнакомое право — всегда нет", () => {
    expect(managerCan(DEPT, "")).toBe(false);
    expect(managerCan(DEPT, "links.outcome.team")).toBe(false);
  });
});
