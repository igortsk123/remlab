import { describe, expect, it } from "vitest";
import { formatPhone, maskPhone, normalizePhone } from "@/lib/lk/phone";
import { codeHash } from "@/lib/lk/login-code";

// Телефон входа в кабинет партнёра и подпись кода: чистые функции, без базы.
describe("телефон входа", () => {
  it("привычные записи приводятся к 7XXXXXXXXXX", () => {
    for (const ok of ["+7 (900) 123-45-67", "8 900 123 45 67", "9001234567", "79001234567", " +7-900-123-45-67 "]) expect(normalizePhone(ok)).toBe("79001234567");
  });
  it("не телефон — null: мусор, короткие, длинные, чужие коды, не строка", () => {
    for (const bad of ["", "abc", "123", "+7 900 12", "+1 202 555 0100", "7900123456789", "6 900 123 45 67", "x".repeat(41), null, undefined, 79001234567]) expect(normalizePhone(bad)).toBeNull();
  });
  it("вид на экране и в подсказках", () => {
    expect(formatPhone("79001234567")).toBe("+7 (900) 123-45-67");
    expect(maskPhone("79001234567")).toBe("+7 (900) ***-**-67");
    expect(formatPhone("bad")).toBe("bad");
    expect(maskPhone("bad")).toBe("***");
  });
});

describe("подпись кода", () => {
  const ENV = { TRIAL_OWN_KEY: "o".repeat(40) } as unknown as NodeJS.ProcessEnv;
  it("стабильна, зависит от сотрудника и кода, в ней нет самого кода", () => {
    const h = codeHash(5, "123456", ENV)!;
    expect(h).toMatch(/^[0-9a-f]{64}$/);
    expect(codeHash(5, "123456", ENV)).toBe(h);
    expect(codeHash(6, "123456", ENV)).not.toBe(h);
    expect(codeHash(5, "123457", ENV)).not.toBe(h);
    expect(h).not.toContain("123456");
  });
  it("нет ключа на сервере (меньше 32 знаков) — подписи нет, входа нет ни у кого", () => {
    expect(codeHash(5, "123456", { TRIAL_OWN_KEY: "short" } as unknown as NodeJS.ProcessEnv)).toBeNull();
    expect(codeHash(5, "123456", {} as unknown as NodeJS.ProcessEnv)).toBeNull();
  });
});
