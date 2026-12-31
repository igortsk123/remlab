import { describe, expect, it } from "vitest";

import {
  companyId,
  managerId,
  planAttach,
  sendBinding,
  sendId,
  staffId,
  type SendBinding,
  type SendRef,
  type StaffRef,
} from "@/contracts/lk-send-binding";
import { randomToken } from "@/lib/token";

// План Астры №086: связь старых отправок (`managers`/`sends`) с сотрудником кабинета (`partner_staff`).
// Приёмка: сотрудник, менеджер, компания и отправка имеют РАЗНЫЕ проверяемые идентификаторы.

const TOKEN_A = randomToken();
const TOKEN_B = randomToken();

const send = (over: Partial<{ s: string; c: string; m: string }> = {}): SendRef => ({
  sendId: sendId.parse(over.s ?? TOKEN_A),
  companyId: companyId.parse(over.c ?? "partner-1"),
  managerId: managerId.parse(over.m ?? "mgr-7"),
});
const staff = (over: Partial<{ id: string; c: string; active: boolean }> = {}): StaffRef => ({
  staffId: staffId.parse(over.id ?? "42"),
  companyId: companyId.parse(over.c ?? "partner-1"),
  active: over.active ?? true,
});

describe("четыре номера не совпадают по виду", () => {
  it("номер сотрудника — только цифры (bigserial), без нуля впереди и не длиннее 19", () => {
    expect(staffId.safeParse("1").success).toBe(true);
    expect(staffId.safeParse("9223372036854775807").success).toBe(true);
    for (const bad of ["", "0", "007", "-5", "4.2", "abc", " 5", "12345678901234567890"]) expect(staffId.safeParse(bad).success, bad).toBe(false);
  });

  it("номер отправки — ровно токен 22 знака; номер сотрудника и менеджера в это поле не проходят", () => {
    expect(sendId.safeParse(TOKEN_A).success).toBe(true);
    expect(sendId.safeParse("42").success).toBe(false);
    expect(sendId.safeParse("mgr-7").success).toBe(false);
    expect(sendId.safeParse(TOKEN_A + "x").success).toBe(false);
  });

  it("токен отправки не может оказаться номером сотрудника (у bigint ≤ 19 знаков, у токена 22)", () => {
    expect(staffId.safeParse(TOKEN_A).success).toBe(false);
    expect(staffId.safeParse("1234567890123456789012").success).toBe(false);
  });

  it("менеджер и компания — непустая строка без пробелов по краям", () => {
    for (const parse of [managerId, companyId]) {
      expect(parse.safeParse("x").success).toBe(true);
      expect(parse.safeParse("").success).toBe(false);
      expect(parse.safeParse(" x").success).toBe(false);
      expect(parse.safeParse("x ").success).toBe(false);
    }
  });

  it("компилятор не даёт подставить один номер вместо другого", () => {
    const st = staffId.parse("42");
    // @ts-expect-error — номер сотрудника не годится как номер менеджера
    const asManager: ReturnType<typeof managerId.parse> = st;
    // @ts-expect-error — обычная строка не годится как номер отправки
    const asSend: ReturnType<typeof sendId.parse> = "42";
    expect([asManager, asSend]).toHaveLength(2);
  });
});

describe("запись связи", () => {
  const good = { sendId: TOKEN_A, companyId: "partner-1", managerId: "mgr-7", staffId: "42", source: "owner_confirmed" };

  it("принимает все четыре номера на своих местах", () => {
    expect(sendBinding.safeParse(good).success).toBe(true);
  });

  it("не принимает номера не на своих местах (сотрудник ↔ отправка)", () => {
    expect(sendBinding.safeParse({ ...good, sendId: "42", staffId: TOKEN_A }).success).toBe(false);
  });

  it("не принимает лишних полей — например, имени или телефона покупателя", () => {
    expect(sendBinding.safeParse({ ...good, buyerName: "Вася" }).success).toBe(false);
    expect(sendBinding.safeParse({ ...good, phone: "+7 900 000-00-00" }).success).toBe(false);
  });

  it("источник — только из списка", () => {
    expect(sendBinding.safeParse({ ...good, source: "by_name" }).success).toBe(false);
  });
});

describe("planAttach — присоединение старой отправки", () => {
  it("новая связь: создаётся одна запись со всеми четырьмя номерами", () => {
    const plan = planAttach({ send: send(), staff: staff(), source: "owner_confirmed", existing: null });
    expect(plan).toEqual({
      action: "create",
      binding: { sendId: TOKEN_A, companyId: "partner-1", managerId: "mgr-7", staffId: "42", source: "owner_confirmed" },
    });
    if (plan.action === "create") expect(sendBinding.safeParse(plan.binding).success).toBe(true);
  });

  it("повторное присоединение того же к тому же: ничего нового, дубликата нет", () => {
    const first = planAttach({ send: send(), staff: staff(), source: "owner_confirmed", existing: null });
    if (first.action !== "create") throw new Error("ожидали create");
    const again = planAttach({ send: send(), staff: staff(), source: "owner_confirmed", existing: first.binding });
    expect(again).toEqual({ action: "noop", binding: first.binding });
  });

  it("повтор не меняет источник уже сохранённой связи", () => {
    const stored: SendBinding = { sendId: sendId.parse(TOKEN_A), companyId: companyId.parse("partner-1"), managerId: managerId.parse("mgr-7"), staffId: staffId.parse("42"), source: "owner_confirmed" };
    const again = planAttach({ send: send(), staff: staff(), source: "contact_confirmed", existing: stored });
    expect(again).toEqual({ action: "noop", binding: stored });
  });

  it("сотрудник из другой компании: чужие ссылки не отдаём", () => {
    expect(planAttach({ send: send(), staff: staff({ c: "partner-2" }), source: "owner_confirmed", existing: null })).toEqual({
      action: "reject",
      reason: "company_mismatch",
    });
  });

  it("остановленный сотрудник: новую связь не создаём", () => {
    expect(planAttach({ send: send(), staff: staff({ active: false }), source: "owner_confirmed", existing: null })).toEqual({
      action: "reject",
      reason: "staff_inactive",
    });
  });

  it("уже сохранённая связь остановленного сотрудника не пропадает: повтор — noop", () => {
    const stored: SendBinding = { sendId: sendId.parse(TOKEN_A), companyId: companyId.parse("partner-1"), managerId: managerId.parse("mgr-7"), staffId: staffId.parse("42"), source: "owner_confirmed" };
    expect(planAttach({ send: send(), staff: staff({ active: false }), source: "owner_confirmed", existing: stored }).action).toBe("noop");
  });

  it("отправка уже у другого сотрудника: молча не перепривязываем", () => {
    const stored: SendBinding = { sendId: sendId.parse(TOKEN_A), companyId: companyId.parse("partner-1"), managerId: managerId.parse("mgr-7"), staffId: staffId.parse("42"), source: "owner_confirmed" };
    expect(planAttach({ send: send(), staff: staff({ id: "43" }), source: "owner_confirmed", existing: stored })).toEqual({
      action: "reject",
      reason: "bound_to_other_staff",
    });
  });

  it("номер сотрудника строка в строку равен номеру менеджера: их перепутали, не привязываем", () => {
    // менеджер с текстовым номером «42» и сотрудник 42 — тот самый случай «не смешивать partner_staff.id и managers.id»
    expect(planAttach({ send: send({ m: "42" }), staff: staff({ id: "42" }), source: "owner_confirmed", existing: null })).toEqual({
      action: "reject",
      reason: "ids_collide",
    });
  });

  it("существующая связь другой отправки не подходит к этой", () => {
    const other: SendBinding = { sendId: sendId.parse(TOKEN_B), companyId: companyId.parse("partner-1"), managerId: managerId.parse("mgr-7"), staffId: staffId.parse("42"), source: "owner_confirmed" };
    expect(planAttach({ send: send(), staff: staff(), source: "owner_confirmed", existing: other })).toEqual({ action: "reject", reason: "ids_collide" });
  });

  it("два разных сотрудника одной компании с одним менеджером получают разные связи, а не одну", () => {
    const a = planAttach({ send: send({ s: TOKEN_A }), staff: staff({ id: "42" }), source: "owner_confirmed", existing: null });
    const b = planAttach({ send: send({ s: TOKEN_B }), staff: staff({ id: "43" }), source: "owner_confirmed", existing: null });
    expect(a.action === "create" && b.action === "create" && a.binding.staffId !== b.binding.staffId && a.binding.sendId !== b.binding.sendId).toBe(true);
  });
});
