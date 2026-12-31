import { describe, expect, it } from "vitest";

import { companyId, managerId, sendId, staffId, type SendBinding, type SendRef } from "@/contracts/lk-send-binding";
import { inRecipientReport, isOwnLinkOfStaff, resolveLinkOwner, type LinkOwner } from "@/lib/usage/link-owner";
import { randomToken } from "@/lib/token";

// План Астры №087: модель принадлежности ссылки. Приёмка: ОТДЕЛЬНО определяются автор и получатель отчётности.

const TOKEN = randomToken();
const sendRef = (over: Partial<{ s: string; c: string; m: string }> = {}): SendRef => ({
  sendId: sendId.parse(over.s ?? TOKEN),
  companyId: companyId.parse(over.c ?? "partner-1"),
  managerId: managerId.parse(over.m ?? "mgr-7"),
});
const binding = (over: Partial<{ s: string; c: string; m: string; st: string }> = {}): SendBinding => ({
  sendId: sendId.parse(over.s ?? TOKEN),
  companyId: companyId.parse(over.c ?? "partner-1"),
  managerId: managerId.parse(over.m ?? "mgr-7"),
  staffId: staffId.parse(over.st ?? "42"),
  source: "owner_confirmed",
});
const ok = (o: LinkOwner) => {
  if (!o.ok) throw new Error(`ожидали ok, получили ${o.reason}`);
  return o;
};

describe("задание: автор — сотрудник, получатель — компания", () => {
  it("номер сотрудника и компания дают автора-сотрудника, а получателем остаётся компания", () => {
    const o = ok(resolveLinkOwner({ kind: "job", companyId: "partner-1", createdByStaffId: 42 }));
    expect(o.author).toEqual({ kind: "staff", staffId: "42", companyId: "partner-1" });
    expect(o.recipient).toEqual({ kind: "company", companyId: "partner-1" });
    expect(o.warnings).toEqual([]);
  });

  it("старое задание без автора: автор неизвестен, получатель — компания (автор не нужен, чтобы ссылка попала в отчёт)", () => {
    const o = ok(resolveLinkOwner({ kind: "job", companyId: "partner-1", createdByStaffId: null }));
    expect(o.author).toEqual({ kind: "unknown" });
    expect(o.recipient).toEqual({ kind: "company", companyId: "partner-1" });
    expect(inRecipientReport(o, { kind: "company", companyId: "partner-1" })).toBe(true);
  });

  it("задание без компании: получателя нет, ссылка ни в чьём отчёте; сотрудник без компании автором не считается", () => {
    const o = ok(resolveLinkOwner({ kind: "job", companyId: null, createdByStaffId: 42 }));
    expect(o.recipient).toEqual({ kind: "none" });
    expect(o.author).toEqual({ kind: "unknown" });
    expect(o.warnings).toEqual(["staff_without_company"]);
    expect(inRecipientReport(o, { kind: "company", companyId: "partner-1" })).toBe(false);
    expect(inRecipientReport(o, { kind: "person", personId: "p-1" })).toBe(false);
  });

  it("кривой номер сотрудника (0, минус, не число) — автор неизвестен, получатель прежний", () => {
    for (const bad of [0, -3, "abc", "007", 1.5]) {
      const o = ok(resolveLinkOwner({ kind: "job", companyId: "partner-1", createdByStaffId: bad }));
      expect(o.author, String(bad)).toEqual({ kind: "unknown" });
      expect(o.warnings, String(bad)).toEqual(["bad_staff_id"]);
      expect(o.recipient, String(bad)).toEqual({ kind: "company", companyId: "partner-1" });
    }
  });

  it("пустая или пробельная компания не считается компанией", () => {
    for (const c of ["", "  ", " partner-1"]) {
      const o = ok(resolveLinkOwner({ kind: "job", companyId: c, createdByStaffId: null }));
      expect(o.recipient, JSON.stringify(c)).toEqual({ kind: "none" });
    }
  });
});

describe("старая отправка: автор — менеджер или связанный сотрудник, получатель — всегда компания отправки", () => {
  it("без связи: автор — менеджер, а не сотрудник; номер менеджера не превращается в номер сотрудника", () => {
    const o = ok(resolveLinkOwner({ kind: "send", send: sendRef({ m: "42" }), binding: null }));
    expect(o.author).toEqual({ kind: "manager", managerId: "42", companyId: "partner-1" });
    expect(o.recipient).toEqual({ kind: "company", companyId: "partner-1" });
    expect(isOwnLinkOfStaff(o, { staffId: "42", companyId: "partner-1" })).toBe(false); // «42» менеджера ≠ сотрудник 42
  });

  it("со связью: автор — сотрудник из связи, получатель — та же компания", () => {
    const o = ok(resolveLinkOwner({ kind: "send", send: sendRef(), binding: binding({ st: "42" }) }));
    expect(o.author).toEqual({ kind: "staff", staffId: "42", companyId: "partner-1" });
    expect(o.recipient).toEqual({ kind: "company", companyId: "partner-1" });
    expect(o.warnings).toEqual([]);
    expect(isOwnLinkOfStaff(o, { staffId: "42", companyId: "partner-1" })).toBe(true);
  });

  it("связь от другой отправки, другой компании или другого менеджера не берётся: автор остаётся менеджером, есть предупреждение", () => {
    const cases: Record<string, SendBinding> = {
      "другая отправка": binding({ s: randomToken() }),
      "другая компания": binding({ c: "partner-2" }),
      "другой менеджер": binding({ m: "mgr-8" }),
    };
    for (const [name, b] of Object.entries(cases)) {
      const o = ok(resolveLinkOwner({ kind: "send", send: sendRef(), binding: b }));
      expect(o.author, name).toEqual({ kind: "manager", managerId: "mgr-7", companyId: "partner-1" });
      expect(o.recipient, name).toEqual({ kind: "company", companyId: "partner-1" });
      expect(o.warnings, name).toEqual(["binding_mismatch"]);
    }
  });
});

describe("личная рекомендательная ссылка: компания или человек, не оба", () => {
  it("человек: он и автор, и получатель; в отчёт компании не попадает", () => {
    const o = ok(resolveLinkOwner({ kind: "referral", companyId: null, personId: "person-9", createdByStaffId: null }));
    expect(o.author).toEqual({ kind: "person", personId: "person-9" });
    expect(o.recipient).toEqual({ kind: "person", personId: "person-9" });
    expect(inRecipientReport(o, { kind: "person", personId: "person-9" })).toBe(true);
    expect(inRecipientReport(o, { kind: "person", personId: "person-8" })).toBe(false);
    expect(inRecipientReport(o, { kind: "company", companyId: "person-9" })).toBe(false); // одинаковая строка у человека и компании — не один и тот же владелец
  });

  it("компания: получатель — компания, автор — сотрудник, который её сделал", () => {
    const o = ok(resolveLinkOwner({ kind: "referral", companyId: "partner-1", personId: null, createdByStaffId: 7 }));
    expect(o.author).toEqual({ kind: "staff", staffId: "7", companyId: "partner-1" });
    expect(o.recipient).toEqual({ kind: "company", companyId: "partner-1" });
  });

  it("и компания, и человек сразу — отказ; пустой номер человека — отказ; такая ссылка никому не показывается", () => {
    const both = resolveLinkOwner({ kind: "referral", companyId: "partner-1", personId: "person-9", createdByStaffId: null });
    expect(both).toEqual({ ok: false, reason: "both_owners" });
    const empty = resolveLinkOwner({ kind: "referral", companyId: null, personId: "  ", createdByStaffId: null });
    expect(empty).toEqual({ ok: false, reason: "empty_person" });
    for (const o of [both, empty]) {
      expect(inRecipientReport(o, { kind: "company", companyId: "partner-1" })).toBe(false);
      expect(inRecipientReport(o, { kind: "person", personId: "person-9" })).toBe(false);
      expect(isOwnLinkOfStaff(o, { staffId: "1", companyId: "partner-1" })).toBe(false);
    }
  });

  it("ни компании, ни человека: получателя нет", () => {
    const o = ok(resolveLinkOwner({ kind: "referral", companyId: null, personId: null, createdByStaffId: null }));
    expect(o.recipient).toEqual({ kind: "none" });
    expect(o.author).toEqual({ kind: "unknown" });
  });
});

describe("автор и получатель — разные вопросы", () => {
  it("отчёт компании решает получатель: ссылку видит её компания, даже если автор неизвестен, и не видит чужая, даже если номер сотрудника тот же", () => {
    const o = ok(resolveLinkOwner({ kind: "job", companyId: "partner-1", createdByStaffId: 42 }));
    expect(inRecipientReport(o, { kind: "company", companyId: "partner-1" })).toBe(true);
    expect(inRecipientReport(o, { kind: "company", companyId: "partner-2" })).toBe(false);
    expect(inRecipientReport(o, { kind: "person", personId: "partner-1" })).toBe(false); // человек с такой же строкой-номером — не компания
  });

  it("«свои ссылки» решает автор: тот же номер сотрудника в другой компании — не автор, другой сотрудник той же компании — не автор", () => {
    const o = ok(resolveLinkOwner({ kind: "job", companyId: "partner-1", createdByStaffId: 42 }));
    expect(isOwnLinkOfStaff(o, { staffId: "42", companyId: "partner-1" })).toBe(true);
    expect(isOwnLinkOfStaff(o, { staffId: "42", companyId: "partner-2" })).toBe(false);
    expect(isOwnLinkOfStaff(o, { staffId: "43", companyId: "partner-1" })).toBe(false);
  });

  it("у ссылки с неизвестным автором получатель есть, а «своей» она ни для кого не бывает", () => {
    const o = ok(resolveLinkOwner({ kind: "job", companyId: "partner-1", createdByStaffId: null }));
    expect(inRecipientReport(o, { kind: "company", companyId: "partner-1" })).toBe(true);
    expect(isOwnLinkOfStaff(o, { staffId: "1", companyId: "partner-1" })).toBe(false);
  });

  it("менять автора связью нельзя без смены получателя наоборот: у отправки получатель не зависит от связи", () => {
    const без = ok(resolveLinkOwner({ kind: "send", send: sendRef(), binding: null }));
    const со = ok(resolveLinkOwner({ kind: "send", send: sendRef(), binding: binding() }));
    expect(без.author).not.toEqual(со.author);
    expect(без.recipient).toEqual(со.recipient);
  });
});
