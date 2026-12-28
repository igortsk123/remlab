import { describe, expect, it } from "vitest";
import { PERMS, can, canView, homeOf, isStaffRole, permsOf, type ActorLite, type Perm } from "@/lib/access/roles";
import { jobAuthor } from "@/lib/access/author";

// Таблица прав людей компании (Z177 зона А): полная матрица «роль × право», агент — только своё задание, флаги агента, ключ компании, куда вести после входа.

const admin: ActorLite = { role: "admin", staffId: 1, canTry: false, canApi: false };
const acc: ActorLite = { role: "accountant", staffId: 2, canTry: false, canApi: false };
const ag = (canTry: boolean, canApi: boolean, staffId = 7): ActorLite => ({ role: "agent", staffId, canTry, canApi });
const key: ActorLite = { role: "company_key", staffId: null, canTry: false, canApi: false };

const MATRIX: Record<string, Perm[]> = {
  admin: [...PERMS],
  accountant: ["finance.view", "finance.invoice", "balance.can_generate", "plans.view.all", "docs.view"],
  agentNone: ["balance.can_generate", "plans.view.own", "plans.edit"],
  agentTry: ["balance.can_generate", "plans.view.own", "plans.edit", "plans.create.try", "plans.create.lk"],
  agentApi: ["balance.can_generate", "plans.view.own", "plans.edit", "plans.create.api", "docs.view"],
  key: ["plans.create.api", "plans.view.all", "plans.extend", "plans.revoke", "balance.can_generate", "finance.view"],
};
const WHO: Record<string, ActorLite> = { admin, accountant: acc, agentNone: ag(false, false), agentTry: ag(true, false), agentApi: ag(false, true), key };

describe("права ролей (Z177)", () => {
  for (const [name, a] of Object.entries(WHO)) {
    it(`${name}: каждое право — ровно по таблице`, () => {
      for (const p of PERMS) expect([p, can(a, p)]).toEqual([p, MATRIX[name]!.includes(p)]);
      expect(new Set(permsOf(a))).toEqual(new Set(MATRIX[name]));
    });
  }

  it("агенту финансы, сотрудники, ключи компании, продление и снятие — нельзя ни при каких флагах", () => {
    for (const a of [ag(false, false), ag(true, true)])
      for (const p of ["finance.view", "finance.invoice", "staff.manage", "company.manage", "keys.company", "plans.extend", "plans.revoke", "plans.view.all"] as Perm[])
        expect([p, can(a, p)]).toEqual([p, false]);
  });

  it("задание: агент — только своё (чужое и без автора — нет); админ — любое; бухгалтер смотрит, но не правит", () => {
    const a = ag(true, false, 7);
    expect(can(a, "plans.edit", { createdBy: 7 })).toBe(true);
    expect(can(a, "plans.edit", { createdBy: 8 })).toBe(false);
    expect(can(a, "plans.edit", { createdBy: null })).toBe(false);
    expect(canView(a, { createdBy: 7 })).toBe(true);
    expect(canView(a, { createdBy: 8 })).toBe(false);
    expect(canView(a, { createdBy: null })).toBe(false);
    expect(can(admin, "plans.edit", { createdBy: 8 })).toBe(true);
    expect(can(admin, "plans.edit", { createdBy: null })).toBe(true);
    expect(canView(acc, { createdBy: 8 })).toBe(true);
    expect(can(acc, "plans.edit", { createdBy: 2 })).toBe(false);
    expect(can(key, "plans.edit", { createdBy: null })).toBe(false);
    expect(canView(key, { createdBy: 8 })).toBe(true);
  });

  it("агент без номера сотрудника своим ничего не считает", () => {
    expect(can({ role: "agent", staffId: null, canTry: true, canApi: true }, "plans.edit", { createdBy: null })).toBe(false);
  });

  it("куда после входа: агент с /try — /try, без — задания; бухгалтер — лимит; админ — задания", () => {
    expect(homeOf(ag(true, false))).toBe("/try");
    expect(homeOf(ag(false, true))).toBe("/lk/zadaniya");
    expect(homeOf(acc)).toBe("/lk/limit");
    expect(homeOf(admin)).toBe("/lk/zadaniya");
  });

  it("остановленная компания: у любой роли — только чтение", () => {
    for (const a of [admin, acc, ag(true, true), key]) {
      const ro = { ...a, readOnly: true };
      for (const p of ["plans.create.try", "plans.create.lk", "plans.create.api", "plans.edit", "plans.extend", "plans.revoke", "finance.invoice", "staff.manage", "balance.can_generate"] as Perm[])
        expect([a.role, p, can(ro, p)]).toEqual([a.role, p, false]);
    }
    expect(can({ ...admin, readOnly: true }, "finance.view")).toBe(true);
    expect(can({ ...ag(true, false), readOnly: true }, "plans.edit", { createdBy: 7 })).toBe(false);
    expect(canView({ ...ag(true, false), readOnly: true }, { createdBy: 7 })).toBe(true);
  });

  it("роль из строки: только три", () => {
    expect(["admin", "accountant", "agent", "owner", "", null, 1].map(isStaffRole)).toEqual([true, true, true, false, false, false, false]);
  });

  it("автор задания: ключ компании — без сотрудника; номер ключа — только у канала api", () => {
    expect(jobAuthor({ partnerId: "p", staffId: null, keyId: "abcd" }, "api")).toEqual({ partnerId: "p", staffId: null, channel: "api", keyId: "abcd" });
    expect(jobAuthor({ partnerId: "p", staffId: 7, keyId: "abcd" }, "try")).toEqual({ partnerId: "p", staffId: 7, channel: "try", keyId: null });
    expect(jobAuthor({ partnerId: "p", staffId: 7, keyId: null }, "lk")).toEqual({ partnerId: "p", staffId: 7, channel: "lk", keyId: null });
  });
});
