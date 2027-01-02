import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { LOGIN_ERRORS, RESEND_SEC, initialLoginState, loginView, reduceLogin, type LoginEvent, type LoginState } from "@/lib/lk/login-state";

// Z4044 · план Астры №37 (О3 «Вход»): общая форма. Вход компании (кабинет партнёра) и вход Админа рисуют ОДНИ шаги из `components/lk/login/*`;
// разница — только два обработчика: «запросить код» и «проверить код» (адрес и тело запроса). Тест без базы и браузера: обработчики — чистые функции
// с подменной `post`, форму смотрим по разметке первого шага и по исходнику. Правильное от неправильного отличает каждая проверка ниже (поломки — в сдаче).
(globalThis as { React?: unknown }).React = React;
const { LoginForm, requestCodeFlow, verifyCodeFlow } = await import("@/components/lk/LoginForm");

type Call = { url: string; body: Record<string, unknown> };
const T0 = 1_800_000_000_000;
const now = () => T0;
/** Подменный `post`: запоминает запросы, отвечает заданным статусом и телом. */
function fake(status: number, json: Record<string, unknown> = {}) {
  const calls: Call[] = [];
  const post = async (url: string, body: unknown) => {
    calls.push({ url, body: body as Record<string, unknown> });
    return { status, json };
  };
  return { calls, post };
}
const boom = async () => {
  throw new Error("сеть");
};
const run = (events: LoginEvent[], from: LoginState = initialLoginState): LoginState => events.reduce(reduceLogin, from);
const PHONE = "+7 900 123-45-67";

describe("обработчик «запросить код»: у кабинета и у Админа разные адреса, шаги одни", () => {
  it("кабинет: POST /api/lk/login с одним полем phone", async () => {
    const f = fake(200, { state: "sent" });
    await requestCodeFlow({ admin: false, phoneText: PHONE, post: f.post, now });
    expect(f.calls).toEqual([{ url: "/api/lk/login", body: { phone: PHONE } }]);
  });

  it("Админ: POST /admin/enter с action «request» и phone", async () => {
    const f = fake(200, { state: "sent" });
    await requestCodeFlow({ admin: true, phoneText: PHONE, post: f.post, now });
    expect(f.calls).toEqual([{ url: "/admin/enter", body: { action: "request", phone: PHONE } }]);
  });

  it.each([false, true])("ответ сервера → событие формы (admin=%s): «ушёл» → код, «нужен бот» → бот, любой другой 200 → бота нет", async (admin) => {
    expect((await requestCodeFlow({ admin, phoneText: PHONE, post: fake(200, { state: "sent" }).post, now })).events).toEqual([{ type: "code-sent" }]);
    expect((await requestCodeFlow({ admin, phoneText: PHONE, post: fake(200, { state: "need_bot" }).post, now })).events).toEqual([{ type: "need-bot" }]);
    const off = await requestCodeFlow({ admin, phoneText: PHONE, post: fake(200, { state: "off" }).post, now });
    expect(off.events).toEqual([{ type: "bot-off" }]);
    expect(off.botOff).toBe(true);
    expect((await requestCodeFlow({ admin, phoneText: PHONE, post: fake(200, { state: "sent" }).post, now })).botOff).toBe(false);
  });

  it("ошибки: 400 — плохой номер, 429 — закрытый вход со временем из ответа, обрыв сети — общий сбой", async () => {
    const bad = await requestCodeFlow({ admin: false, phoneText: "1", post: fake(400).post, now });
    expect(run(bad.events).error).toBe("badPhone");
    const closed = await requestCodeFlow({ admin: false, phoneText: PHONE, post: fake(429, { retryAfterSec: 120 }).post, now });
    expect(run(closed.events).blockedUntil).toBe(T0 + 120_000);
    const lockedNoTime = await requestCodeFlow({ admin: true, phoneText: PHONE, post: fake(429, { error: "locked" }).post, now });
    expect(run(lockedNoTime.events).blockedUntil).toBe(T0 + 15 * 60 * 1000);
    const rate = await requestCodeFlow({ admin: true, phoneText: PHONE, post: fake(429, {}).post, now });
    expect(run(rate.events).blockedUntil).toBe(T0 + 60 * 1000);
    const down = await requestCodeFlow({ admin: false, phoneText: PHONE, post: boom, now });
    expect(down.events).toEqual([{ type: "network-error" }]);
    expect(run(down.events).error).toBe("server");
    expect(run((await requestCodeFlow({ admin: false, phoneText: PHONE, post: fake(500).post, now })).events).error).toBe("server");
  });

  it("«ушёл» ведёт на шаг кода с минутой до повтора; «нужен бот» — на шаг бота; «бота нет» — на постоянный код", async () => {
    const step = async (json: Record<string, unknown>) => run((await requestCodeFlow({ admin: false, phoneText: PHONE, post: fake(200, json).post, now })).events);
    const sent = await step({ state: "sent" });
    expect(sent.step).toBe("code");
    expect(sent.resendIn).toBe(RESEND_SEC);
    expect((await step({ state: "need_bot" })).step).toBe("bot");
    expect((await step({ state: "off" })).step).toBe("perm");
  });
});

describe("обработчик «проверить код»: тело запроса и куда идти после входа", () => {
  it("кабинет: POST /api/lk/login/verify с phone, code, kind; без next ключа next в теле нет", async () => {
    const f = fake(200, { next: "/lk/limit" });
    const r = await verifyCodeFlow({ admin: false, next: null, phoneText: PHONE, code: "123456", way: "tg", post: f.post, now });
    expect(f.calls).toEqual([{ url: "/api/lk/login/verify", body: { phone: PHONE, code: "123456", kind: "tg" } }]);
    expect("next" in f.calls[0]!.body).toBe(false);
    expect(r).toEqual({ events: [], goto: "/lk/limit" });
  });

  it("кабинет: проверенный путь возврата next уходит в теле запроса", async () => {
    const f = fake(200, { next: "/lk/plans" });
    await verifyCodeFlow({ admin: false, next: "/lk/plans", phoneText: PHONE, code: "123456", way: "perm", post: f.post, now });
    expect(f.calls[0]!.body).toEqual({ phone: PHONE, code: "123456", kind: "perm", next: "/lk/plans" });
  });

  it("Админ: POST /admin/enter с action «verify»; next в тело не попадает, даже если форме его дали", async () => {
    const f = fake(200, { next: "/admin/partners" });
    const r = await verifyCodeFlow({ admin: true, next: "/lk/plans", phoneText: PHONE, code: "654321", way: "perm", post: f.post, now });
    expect(f.calls).toEqual([{ url: "/admin/enter", body: { action: "verify", phone: PHONE, code: "654321", kind: "perm" } }]);
    expect(r.goto).toBe("/admin/partners");
  });

  it("200 без строки next — не вход: общий сбой, переход не выполняется", async () => {
    for (const json of [{}, { next: 5 }, { next: null }]) {
      const r = await verifyCodeFlow({ admin: false, next: null, phoneText: PHONE, code: "123456", way: "tg", post: fake(200, json).post, now });
      expect(r.goto).toBeNull();
      expect(run(r.events).error).toBe("server");
    }
  });

  it("неверный код: из поля Телеграма — «Неверный код», из постоянного — «неверный телефон или код» (слова из модели)", async () => {
    const tg = await verifyCodeFlow({ admin: false, next: null, phoneText: PHONE, code: "111111", way: "tg", post: fake(401).post, now });
    expect(tg.goto).toBeNull();
    expect(run(tg.events).error).toBe("wrongTg");
    const perm = await verifyCodeFlow({ admin: true, next: null, phoneText: PHONE, code: "111111", way: "perm", post: fake(401).post, now });
    expect(run(perm.events).error).toBe("wrong");
    expect(LOGIN_ERRORS.wrongTg).not.toBe(LOGIN_ERRORS.wrong);
  });

  it("закрытый вход при проверке: 429 со временем из ответа; 400 при проверке — общий сбой, не «плохой номер»; сеть — сбой", async () => {
    const closed = await verifyCodeFlow({ admin: false, next: null, phoneText: PHONE, code: "111111", way: "tg", post: fake(429, { retryAfterSec: 30 }).post, now });
    const s = run(closed.events);
    expect(s.blockedUntil).toBe(T0 + 30_000);
    expect(loginView(s, T0).view).toBe("blocked");
    expect(run((await verifyCodeFlow({ admin: false, next: null, phoneText: PHONE, code: "111111", way: "tg", post: fake(400).post, now })).events).error).toBe("server");
    expect((await verifyCodeFlow({ admin: true, next: null, phoneText: PHONE, code: "111111", way: "perm", post: boom, now })).events).toEqual([{ type: "network-error" }]);
  });
});

describe("ошибка поля на каждом шаге — с role=alert, как в прежней форме (читалка экрана и спеки ищут её так)", () => {
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\—]/g, "\\$&");
  const html = async () => {
    const code = await import("@/components/lk/login/CodeStep");
    const perm = await import("@/components/lk/login/PermanentStep");
    const noop = () => undefined;
    const atCode = run([{ type: "code-sent" }]);
    const wrongTg = run([{ type: "submit-code", code: "12", now: T0 }], atCode);
    const atPerm = run([{ type: "bot-off" }]);
    const badPhone = run([{ type: "submit-phone", phoneText: "1", now: T0 }], atPerm);
    const badCode = run([{ type: "submit-code", code: "12", now: T0 }], atPerm);
    return {
      code: renderToStaticMarkup(createElement(code.CodeStep, { state: wrongTg, now: T0, phoneText: PHONE, botLabel: "@b", botLink: null, blockedAt: "", code: "12", onCodeChange: noop, onSubmit: noop, onResend: noop, onChangePhone: noop, onPerm: noop })),
      permPhone: renderToStaticMarkup(createElement(perm.PermanentStep, { state: badPhone, now: T0, botOff: false, phoneText: "1", onPhoneChange: noop, code: "", onCodeChange: noop, onSubmit: noop, onInvalid: noop, onGetTg: noop, contact: null, blockedAt: "" })),
      permCode: renderToStaticMarkup(createElement(perm.PermanentStep, { state: badCode, now: T0, botOff: false, phoneText: PHONE, onPhoneChange: noop, code: "12", onCodeChange: noop, onSubmit: noop, onInvalid: noop, onGetTg: noop, contact: null, blockedAt: "" })),
    };
  };
  it("шаг кода: ошибка «не 6 цифр» стоит в role=alert", async () => {
    expect((await html()).code).toMatch(new RegExp(`<[a-z]+ role="alert"[^>]*>${esc(LOGIN_ERRORS.badCode)}<`));
  });
  it("постоянный код: ошибка телефона и ошибка кода — каждая в role=alert", async () => {
    const h = await html();
    expect(h.permPhone).toMatch(new RegExp(`role="alert"[^>]*>${esc(LOGIN_ERRORS.badPhone)}<`));
    expect(h.permCode).toMatch(new RegExp(`role="alert"[^>]*>${esc(LOGIN_ERRORS.badCode)}<`));
  });
});

describe("форма: общие шаги, разные обработчики", () => {
  const html = (admin: boolean) => renderToStaticMarkup(createElement(LoginForm, { contact: null, botLink: null, admin }));
  const src = readFileSync("components/lk/LoginForm.tsx", "utf8");

  it("форма отдаёт путь возврата next в проверку кода, а не свой (иначе партнёр после входа теряет /try или /lk/…)", () => {
    expect(src).toMatch(/await verifyCodeFlow\(\{ admin, next, phoneText,/);
  });

  it("после входа форма идёт ровно туда, куда сказал сервер (r.goto), и больше нигде не переходит сама", () => {
    expect(src.match(/window\.location\.assign\(/g)).toHaveLength(1);
    expect(src).toContain("window.location.assign(r.goto);");
  });

  it("первый экран — шаг «Телефон» у обоих входов; различаются надпись и два текста шага", () => {
    const partner = html(false);
    const admin = html(true);
    for (const h of [partner, admin]) {
      expect(h.match(/data-step="/g)).toHaveLength(1);
      expect(h).toContain('data-step="phone"');
    }
    expect(partner).toContain("RemLab ЛК");
    expect(partner).not.toContain("RemLab Админ");
    expect(partner).toContain('href="/admin/vhod"');
    expect(admin).toContain("RemLab Админ");
    expect(admin).toContain("Вход в «Админ»");
    expect(admin).toContain('href="/lk/vhod"');
  });

  it("форма подключает все четыре общих шага по одному разу и не рисует свои поля", () => {
    for (const s of ["PhoneStep", "CodeStep", "BotStep", "PermanentStep"]) {
      expect(src, s).toContain(`from "@/components/lk/login/${s}"`);
      expect(src.match(new RegExp(`<${s}\\b`, "g")), s).toHaveLength(1);
    }
    expect(src).not.toContain("<Input");
    expect(src).not.toContain("<form");
  });

  it("запросы — только в двух обработчиках: адреса кабинета и Админа записаны там и нигде больше", () => {
    for (const url of ["/api/lk/login\"", "/api/lk/login/verify", "/admin/enter"]) expect(src.split(url).length - 1, url).toBeGreaterThanOrEqual(1);
    expect(src.match(/"\/admin\/enter"/g)).toHaveLength(2);
    expect(src.match(/"\/api\/lk\/login"/g)).toHaveLength(1);
    expect(src.match(/"\/api\/lk\/login\/verify"/g)).toHaveLength(1);
    expect(src.match(/\bfetch\(/g)).toHaveLength(1);
  });

  it("слова ошибок и числа — из общей модели: своих копий в форме нет", () => {
    for (const text of Object.values(LOGIN_ERRORS)) expect(src.includes(text), text).toBe(false);
    expect(src).not.toMatch(/\b60\b|15 \* 60/);
  });
});
