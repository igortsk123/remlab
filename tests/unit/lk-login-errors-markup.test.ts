import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Input, type FieldInputProps } from "@/components/lk/ui/Input";
import { LOGIN_ERRORS, initialLoginState, type LoginErrorKey, type LoginState } from "@/lib/lk/login-state";

// Z4044 круг 2 (вердикт p24: два действующих e2e входа красные): шаги входа должны отдавать ту же разметку ошибок, что и прежняя форма, — её читают e2e из main
// (`e2e/lk/vhod/forma-podskazka.spec.ts`: ровно один `p[role=alert]` под полем телефона; `postoyannyj.spec.ts`: после неверного постоянного кода aria-invalid=true у ОБОИХ полей, сообщение одно).
// Здесь — то же на разметке (`renderToStaticMarkup`), чтобы поломка видна до браузера.

(globalThis as { React?: unknown }).React = React;
const { PhoneStep } = await import("@/components/lk/login/PhoneStep");
const { PermanentStep } = await import("@/components/lk/login/PermanentStep");

const T0 = 1_800_000_000_000;
const GOOD_PHONE = "+7 900 123-45-67";
const inputs = (h: string): string[] => h.match(/<input\b[^>]*>/g) ?? [];
const invalid = (tag: string): boolean => /\saria-invalid="true"/.test(tag);
const alerts = (h: string): string[] => h.match(/<[a-z]+\b[^>]*role="alert"[^>]*>/g) ?? [];
const withError = (key: LoginErrorKey | null, step: LoginState["step"] = "phone"): LoginState => ({ ...initialLoginState, step, error: key }) as LoginState;

const phone = (state: LoginState, phoneText = ""): string =>
  renderToStaticMarkup(createElement(PhoneStep, { state, now: T0, phoneText, onPhoneChange: () => undefined, onSubmit: () => undefined, onPermanent: () => undefined }));
const perm = (state: LoginState): string =>
  renderToStaticMarkup(
    createElement(PermanentStep, {
      state, now: T0, botOff: false, phoneText: GOOD_PHONE, onPhoneChange: () => undefined, code: "", onCodeChange: () => undefined, onSubmit: () => undefined,
      onInvalid: () => undefined, onGetTg: () => undefined, contact: null, blockedAt: "14:35",
    } as never),
  );

describe("поле ввода: invalid без текста ошибки", () => {
  const render = (p: Partial<FieldInputProps>) => renderToStaticMarkup(createElement(Input, { label: "Код", ...p } as FieldInputProps));
  it("invalid: поле помечено ошибочным (aria-invalid, data-field-state=error, красная рамка), а текста, значка и сообщения нет", () => {
    const h = render({ value: "1", invalid: true });
    expect(invalid(inputs(h)[0]!)).toBe(true);
    expect(h).toContain('data-field-state="error"');
    expect(h).toContain("ring-error");
    expect(h).not.toContain("<svg");
    expect(alerts(h)).toEqual([]);
    expect(h).not.toContain('slot="errorMessage"');
  });
  it("без invalid и без ошибки поле обычное; с текстом ошибки — как прежде: текст, значок, aria-invalid", () => {
    const plain = render({ value: "1" });
    expect(invalid(inputs(plain)[0]!)).toBe(false);
    expect(plain).not.toContain('data-field-state="error"');
    const withText = render({ value: "1", error: "Неверный код" });
    expect(invalid(inputs(withText)[0]!)).toBe(true);
    expect(withText).toContain("Неверный код");
    expect(withText).toContain("<svg");
    expect(invalid(inputs(render({ value: "1", invalid: false }))[0]!)).toBe(false);
  });
});

describe("шаг «Телефон»: ошибка — одна строка <p role=alert> под полем, поле красное", () => {
  it("пустой телефон: ровно один role=alert и это <p> с текстом; поле aria-invalid", () => {
    const h = phone(withError("emptyPhone"));
    expect(alerts(h)).toHaveLength(1);
    expect(alerts(h)[0]).toMatch(/^<p\b/);
    expect(h).toMatch(new RegExp(`<p\\b[^>]*role="alert"[^>]*>${LOGIN_ERRORS.emptyPhone.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}</p>`));
    expect(invalid(inputs(h)[0]!)).toBe(true);
  });
  it("без ошибки: ни сообщения, ни красного поля", () => {
    const h = phone(withError(null));
    expect(alerts(h)).toEqual([]);
    expect(invalid(inputs(h)[0]!)).toBe(false);
  });
});

describe("шаг «Постоянный код»: при ошибке красными оба поля, сообщение одно", () => {
  it("ошибка телефона: оба поля aria-invalid, сообщение одно (под телефоном)", () => {
    const h = perm(withError("badPhone", "perm"));
    expect(inputs(h)).toHaveLength(2);
    expect(inputs(h).map(invalid)).toEqual([true, true]);
    expect(alerts(h)).toHaveLength(1);
    expect(h).toContain(LOGIN_ERRORS.badPhone);
  });
  it("ошибка кода (неверный код с сервера): оба поля aria-invalid, сообщение одно", () => {
    const h = perm(withError("badCode", "perm"));
    expect(inputs(h).map(invalid)).toEqual([true, true]);
    expect(alerts(h)).toHaveLength(1);
    expect(h).toContain(LOGIN_ERRORS.badCode);
  });
  it("ошибки нет — оба поля обычные и сообщений нет", () => {
    const h = perm(withError(null, "perm"));
    expect(inputs(h).map(invalid)).toEqual([false, false]);
    expect(alerts(h)).toEqual([]);
  });
});
