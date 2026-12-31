import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { LOGIN_ERROR_KINDS, LOGIN_ERROR_TEXT, loginErrorKind, loginErrorText } from "@/lib/lk/login-errors";

// Z3421: ответ сервера входа → один из пяти видов ошибки; тексты ru/en. Коды ответов — как в app/api/lk/login/route.ts и verify/route.ts.
describe("verify: код ответа → вид ошибки", () => {
  it("401 bad (нет такого телефона и неверный код — одинаково, не раскрываем номер) → wrong_code", () => {
    expect(loginErrorKind("verify", 401, { error: "bad" })).toBe("wrong_code");
  });
  it("429 locked / rate → rate_limit", () => {
    expect(loginErrorKind("verify", 429, { error: "locked" })).toBe("rate_limit");
    expect(loginErrorKind("verify", 429, { error: "rate", retryAfterSec: 30 })).toBe("rate_limit");
    expect(loginErrorKind("verify", 429, {})).toBe("rate_limit");
  });
  it("expired → expired; no_access называет только сам сервер", () => {
    expect(loginErrorKind("verify", 401, { error: "expired" })).toBe("expired");
    expect(loginErrorKind("verify", 403, { error: "no_access" })).toBe("no_access");
  });
  it("не наши случаи → null: успех, 400 bad (нет kind), 403 forbidden, 500 server, мусорное тело", () => {
    expect(loginErrorKind("verify", 200, { ok: true, next: "/lk/limit" })).toBeNull();
    expect(loginErrorKind("verify", 400, { error: "bad" })).toBeNull();
    expect(loginErrorKind("verify", 403, { error: "forbidden" })).toBeNull();
    expect(loginErrorKind("verify", 500, { error: "server" })).toBeNull();
    expect(loginErrorKind("verify", 401, null)).toBeNull();
    expect(loginErrorKind("verify", 401, "bad")).toBeNull();
    expect(loginErrorKind("verify", 401, { error: 5 })).toBeNull();
  });
  it("номер не раскрывается: ни один действующий ответ verify не даёт no_access", () => {
    for (const [status, error] of [[401, "bad"], [429, "locked"], [429, "rate"], [400, "bad"], [403, "forbidden"], [500, "server"]] as const) {
      expect(loginErrorKind("verify", status, { error })).not.toBe("no_access");
    }
  });
});

describe("login (запрос и повторная отправка кода): код ответа → вид ошибки", () => {
  it("429 rate → rate_limit; 5xx → resend_failed", () => {
    expect(loginErrorKind("login", 429, { error: "rate", retryAfterSec: 60 })).toBe("rate_limit");
    expect(loginErrorKind("login", 500, {})).toBe("resend_failed");
    expect(loginErrorKind("login", 502, { error: "server" })).toBe("resend_failed");
  });
  it("200 sent / no_bot, 400 bad_phone, 403 forbidden → null; no_access — только если назвал сервер", () => {
    expect(loginErrorKind("login", 200, { state: "sent" })).toBeNull();
    expect(loginErrorKind("login", 200, { state: "no_bot" })).toBeNull();
    expect(loginErrorKind("login", 400, { error: "bad_phone" })).toBeNull();
    expect(loginErrorKind("login", 403, { error: "forbidden" })).toBeNull();
    expect(loginErrorKind("login", 403, { error: "no_access" })).toBe("no_access");
  });
});

describe("тексты", () => {
  const RU = /[А-Яа-яЁё]/;
  it("ровно пять видов, у каждого непустой русский и английский текст", () => {
    expect([...LOGIN_ERROR_KINDS].sort()).toEqual(["expired", "no_access", "rate_limit", "resend_failed", "wrong_code"]);
    for (const lang of ["ru", "en"] as const) {
      expect(Object.keys(LOGIN_ERROR_TEXT[lang]).sort()).toEqual([...LOGIN_ERROR_KINDS].sort());
      for (const k of LOGIN_ERROR_KINDS) expect(loginErrorText(k, lang).trim().length).toBeGreaterThan(3);
    }
  });
  it("в английских строках нет кириллицы, в русских — есть", () => {
    for (const k of LOGIN_ERROR_KINDS) {
      expect(loginErrorText(k, "en")).not.toMatch(RU);
      expect(loginErrorText(k, "ru")).toMatch(RU);
    }
  });
  it("тексты из задания дословно; язык по умолчанию — русский", () => {
    expect(loginErrorText("wrong_code")).toBe("Неверный код");
    expect(loginErrorText("expired")).toBe("Срок действия кода истёк");
    expect(loginErrorText("rate_limit")).toBe("Слишком много попыток, попробуйте позже");
    expect(loginErrorText("no_access")).toBe("Нет доступа: этого номера нет среди сотрудников");
  });
  it("русский и английский текст каждого вида разные; тексты разных видов не совпадают", () => {
    for (const k of LOGIN_ERROR_KINDS) expect(loginErrorText(k, "ru")).not.toBe(loginErrorText(k, "en"));
    for (const lang of ["ru", "en"] as const) expect(new Set(LOGIN_ERROR_KINDS.map((k) => loginErrorText(k, lang))).size).toBe(LOGIN_ERROR_KINDS.length);
  });
});

describe("действующее поведение не тронуто", () => {
  it("маршруты входа по-прежнему отвечают теми кодами, из которых модуль выводит вид (bad / locked / rate / bad_phone)", () => {
    const verify = readFileSync("app/api/lk/login/verify/route.ts", "utf8");
    const login = readFileSync("app/api/lk/login/route.ts", "utf8");
    expect(verify).toContain('r.reason === "locked" ? 429 : 401');
    expect(verify).toContain('error: "rate"');
    expect(login).toContain('error: "rate"');
    expect(login).toContain('error: "bad_phone"');
  });
});
