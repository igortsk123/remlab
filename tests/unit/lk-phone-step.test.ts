// Общий шаг «Телефон» входа (план Астры № 033, Z3853): поле, подтверждение, ожидание, закрытый вход, ошибка, возврат на шаг.
// Файл назван .test.ts (а не .test.tsx из брифа): vitest.config.ts берёт только tests/unit/**/*.test.ts — файл .test.tsx не запускался бы ни здесь, ни в CI (так же К3, Z3172).
// Окружение — node без браузера: смотрим разметку `renderToStaticMarkup` и вызываем обработчики прямо из дерева шага (шаг без хуков — его можно вызвать как функцию).
// Числа и время условные; ожидаемые слова записаны руками и сверены с действующей формой `components/lk/LoginForm.tsx` чтением её исходника.
import { readFileSync } from "node:fs";
import React, { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { PHONE_STEP_TEXT, PhoneStep, phoneAfterBlur, phoneStepModel, type PhoneStepProps } from "@/components/lk/login/PhoneStep";
import { LOGIN_ERRORS, initialLoginState, reduceLogin, type LoginState } from "@/lib/lk/login-state";

(globalThis as { React?: unknown }).React = React;                                       // JSX классического вида, как в других тестах страниц

const NOW = Date.parse("2026-12-30T14:00:00.000Z");
const PHONE = "+7 900 123-45-67";
const hhmm = (ms: number) => `${String(new Date(ms).getHours()).padStart(2, "0")}:${String(new Date(ms).getMinutes()).padStart(2, "0")}`;   // по часам браузера, как «Вход откроется в 14:35»
const st = (p: Partial<LoginState> = {}): LoginState => ({ ...initialLoginState, ...p });

function props(over: Partial<PhoneStepProps> = {}): PhoneStepProps {
  return { state: st(), now: NOW, phoneText: "", onPhoneChange: vi.fn(), onPhoneBlur: vi.fn(), onSubmit: vi.fn(), onPermanent: vi.fn(), ...over };
}
const html = (over: Partial<PhoneStepProps> = {}) => renderToStaticMarkup(createElement(PhoneStep, props(over)));
const tag = (h: string, name: string) => h.match(new RegExp(`<${name}\\b[^>]*>`))?.[0] ?? "";
const attr = (t: string, name: string) => t.match(new RegExp(`\\s${name}="([^"]*)"`, "i"))?.[1];   // имена атрибутов React отдаёт то строчными, то как в JSX (autoComplete)
const textOf = (h: string) => h.replace(/<svg[\s\S]*?<\/svg>/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

/** Поиск элемента в дереве, которое вернул шаг (у самих `Input` и `Button` внутрь не заходим — нужны их свойства). */
function find(node: ReactNode, pred: (e: ReactElement<Record<string, unknown>>) => boolean): ReactElement<Record<string, unknown>> | null {
  if (Array.isArray(node)) { for (const n of node) { const f = find(n, pred); if (f) return f; } return null; }
  if (!isValidElement(node)) return null;
  const e = node as ReactElement<Record<string, unknown>>;
  if (pred(e)) return e;
  return find(e.props.children as ReactNode, pred);
}
const tree = (over: Partial<PhoneStepProps> = {}) => PhoneStep(props(over)) as ReactElement<Record<string, unknown>>;

const { LoginForm } = await import("@/components/lk/LoginForm");
describe("шаг «Телефон»: слова — как на экране входа", () => {
  // Z4044 (№37): форма подключена к шагу — слова сверяем по разметке настоящей формы (первый шаг «Телефон»), а не по тексту её исходника.
  const formHtml = (admin: boolean) => renderToStaticMarkup(createElement(LoginForm, { contact: "help@example.test", botLink: null, admin }));
  const plain = (s: string) => s.replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&amp;/g, "&");
  it("каждая фраза шага стоит на экране входа: кабинет и «Админ» (форма подключена к шагу)", () => {
    const partner = plain(formHtml(false));
    const admin = plain(formHtml(true));
    for (const w of [PHONE_STEP_TEXT.partner.title, PHONE_STEP_TEXT.partner.lead, PHONE_STEP_TEXT.submit, PHONE_STEP_TEXT.permanent, PHONE_STEP_TEXT.otherAdmin, PHONE_STEP_TEXT.label]) {
      expect(partner.includes(w), `нет на экране кабинета: «${w}»`).toBe(true);
    }
    for (const w of [PHONE_STEP_TEXT.admin.title, PHONE_STEP_TEXT.admin.lead, PHONE_STEP_TEXT.submit, PHONE_STEP_TEXT.permanent, PHONE_STEP_TEXT.otherPartner, PHONE_STEP_TEXT.label]) {
      expect(admin.includes(w), `нет на экране «Админ»: «${w}»`).toBe(true);
    }
    expect(partner).toContain('data-step="phone"');
    expect(admin).toContain('data-step="phone"');
  });
  it("форма берёт шаг «Телефон» из общего файла, а не рисует свой", () => {
    const form = readFileSync("components/lk/LoginForm.tsx", "utf8");
    expect(form).toContain('from "@/components/lk/login/PhoneStep"');
    expect(form).toContain("<PhoneStep");
    for (const w of [PHONE_STEP_TEXT.submit, PHONE_STEP_TEXT.permanent, PHONE_STEP_TEXT.otherAdmin]) expect(form.includes(`"${w}"`), `в форме своя копия «${w}»`).toBe(false);
  });
  it("слова ошибок поля — из login-state (шаг читает их оттуда, своих не держит)", () => {
    const step = readFileSync("components/lk/login/PhoneStep.tsx", "utf8");
    for (const k of ["emptyPhone", "badPhone", "server"] as const) expect(step.includes(JSON.stringify(LOGIN_ERRORS[k])), LOGIN_ERRORS[k]).toBe(false);
    expect(step).toContain("loginView(");
  });
  it("«Отправляем…» — слово из макета «Вход» (кадр forma-zagruzka), в старой форме его не было (там только значок на кнопке)", () => {
    expect(PHONE_STEP_TEXT.sending).toBe("Отправляем…");
  });
});

describe("что показывает шаг (модель)", () => {
  it("открытый шаг кабинета партнёра: заголовок, кнопка, ссылка на вход администратора, ни ошибки, ни плашки", () => {
    expect(phoneStepModel(st(), NOW)).toEqual({
      title: "Вход в кабинет партнёра", lead: PHONE_STEP_TEXT.partner.lead, buttonLabel: "Получить код в Телеграме", waiting: false, blocked: false,
      error: null, plate: null, otherHref: "/admin/vhod", otherLabel: "Вход для администратора",
    });
  });
  it("«Админ»: свой заголовок, свой текст, ссылка на вход партнёров", () => {
    const m = phoneStepModel(st(), NOW, true);
    expect([m.title, m.lead, m.otherHref, m.otherLabel]).toEqual(["Вход в «Админ»", PHONE_STEP_TEXT.admin.lead, "/lk/vhod", "Вход для партнёров"]);
  });
  it("ожидание: кнопка «Отправляем…», поле закрыто от правок, это не блокировка", () => {
    const m = phoneStepModel(st({ waiting: true }), NOW);
    expect([m.buttonLabel, m.waiting, m.blocked, m.error, m.plate]).toEqual(["Отправляем…", true, false, null, null]);
  });
  it("ошибка поля: слова из login-state; плашки нет, ожидания нет", () => {
    for (const k of ["emptyPhone", "badPhone", "server"] as const) {
      const m = phoneStepModel(st({ error: k }), NOW);
      expect([m.error, m.plate, m.waiting, m.blocked]).toEqual([LOGIN_ERRORS[k], null, false, false]);
    }
  });
  it("закрытый вход: плашка со временем открытия, кнопка неактивна, ошибка поля не показывается; ровно в срок вход уже открыт", () => {
    const until = NOW + 35 * 60_000;
    const m = phoneStepModel(st({ blockedUntil: until, error: "server" }), NOW);
    expect([m.blocked, m.error, m.plate, m.buttonLabel]).toEqual([true, null, `Слишком много попыток. Вход откроется в ${hhmm(until)}.`, "Получить код в Телеграме"]);
    expect(phoneStepModel(st({ blockedUntil: until }), until - 1).blocked).toBe(true);
    const open = phoneStepModel(st({ blockedUntil: until }), until);
    expect([open.blocked, open.plate]).toEqual([false, null]);
  });
  it("блокировка важнее ожидания: кнопка не вертится, плашка на месте", () => {
    const m = phoneStepModel(st({ waiting: true, blockedUntil: NOW + 60_000 }), NOW);
    expect([m.blocked, m.waiting, m.buttonLabel]).toEqual([true, false, "Получить код в Телеграме"]);
  });
});

describe("разметка шага", () => {
  it("поле: подпись связана с полем, тип телефон, подсказка клавиатуре, пример, введённый номер на месте", () => {
    const h = html({ phoneText: PHONE });
    const input = tag(h, "input"), id = attr(input, "id");
    expect(id).toBeTruthy();
    expect(attr(tag(h, "label"), "for")).toBe(id);
    expect(textOf(h.match(/<label\b[\s\S]*?<\/label>/)![0]).replace(/\s*\*$/, "")).toBe("Телефон");   // «*» в разметке есть, но скрыт: поле не «обязательное» по атрибуту
    expect([attr(input, "type"), attr(input, "autocomplete"), attr(input, "inputmode"), attr(input, "placeholder"), attr(input, "value")]).toEqual(["tel", "tel", "tel", "+7 900 123-45-67", PHONE]);
    expect(h.match(/<input\b/g)).toHaveLength(1);
    expect(input).not.toMatch(/\sreadonly/i);
    expect(attr(tag(h, "form"), "data-step")).toBe("phone");
    expect(tag(h, "form")).toMatch(/\snovalidate/i);
    expect(attr(tag(html({ className: "w-full" }), "form"), "class")).toContain("w-full");   // рамку и ширину задаёт общая форма
    for (const pred of [(e: ReactElement<Record<string, unknown>>) => e.props.children === PHONE_STEP_TEXT.permanent, (e: ReactElement<Record<string, unknown>>) => e.props["data-testid"] === "vhod-other"]) {
      expect(String(find(tree(), pred)!.props.className)).toContain("min-h-11");   // две ссылки-кнопки: цель нажатия ≥ 44 px на телефоне
    }
  });
  it("заголовок один, первого уровня; подтверждение — кнопка отправки формы с подписью", () => {
    const h = html();
    expect(h.match(/role="heading"/g)).toHaveLength(1);
    expect(h).toContain('aria-level="1"');
    const btn = h.match(/<button\b[^>]*type="submit"[^>]*>[\s\S]*?<\/button>/)![0];
    expect(textOf(btn)).toBe("Получить код в Телеграме");
    expect(btn.match(/^<button\b[^>]*>/)![0]).not.toMatch(/\sdisabled(=|\s|>)/);
  });
  it("ошибка: красное поле с текстом, связь поля с текстом, сообщение для читалки; на кнопке прежняя подпись", () => {
    const h = html({ phoneText: "12", state: st({ error: "badPhone" }) });
    const input = tag(h, "input");
    expect(attr(input, "aria-invalid")).toBe("true");
    const desc = attr(input, "aria-describedby")!;
    expect(desc).toBeTruthy();
    expect(h).toContain('role="alert"');
    expect(textOf(h)).toContain(LOGIN_ERRORS.badPhone);
    expect(attr(input, "value")).toBe("12");                                   // значение при ошибке не стёрто
    expect(h).toContain('data-field-state="error"');
    expect(html()).not.toContain('role="alert"');
  });
  it("ожидание: «Отправляем…» видно, поле только для чтения (значение на месте), ошибок нет", () => {
    const h = html({ phoneText: PHONE, state: st({ waiting: true }) });
    expect(textOf(h)).toContain("Отправляем…");
    expect(tag(h, "input")).toMatch(/\sreadonly/i);
    expect(attr(tag(h, "input"), "value")).toBe(PHONE);
    expect(h).not.toContain('role="alert"');
  });
  it("закрытый вход: плашка с временем, кнопка отправки неактивна", () => {
    const until = NOW + 35 * 60_000;
    const h = html({ phoneText: PHONE, state: st({ blockedUntil: until }) });
    expect(textOf(h)).toContain(`Слишком много попыток. Вход откроется в ${hhmm(until)}.`);
    expect(h).toContain('role="alert"');                                        // плашку читалка произносит сама
    const btn = h.match(/<button\b[^>]*type="submit"[^>]*>/)![0];
    expect(btn).toMatch(/\sdisabled(=|\s|>)/);
  });
  it("ссылки: «постоянным кодом» — кнопка (не отправляет форму), «Вход для …» — ссылка с нужным адресом", () => {
    const h = html();
    expect(h).toMatch(/<button\b(?![^>]*type="submit")[^>]*type="button"[^>]*>[\s\S]*?Войти постоянным кодом/);
    const a = h.match(/<a\b[^>]*data-testid="vhod-other"[^>]*>[\s\S]*?<\/a>/)![0];
    expect([attr(a, "href"), textOf(a)]).toEqual(["/admin/vhod", "Вход для администратора"]);
    const b = html({ admin: true }).match(/<a\b[^>]*data-testid="vhod-other"[^>]*>[\s\S]*?<\/a>/)![0];
    expect([attr(b, "href"), textOf(b)]).toEqual(["/lk/vhod", "Вход для партнёров"]);
  });
  it("«Нет доступа?»: есть почта — ссылка mailto с темой, нет — просьба подключить телефон", () => {
    const withMail = html({ contact: "help@example.ru" });
    expect(withMail).toContain(`href="mailto:help@example.ru?subject=${encodeURIComponent("Доступ к кабинету RemLab")}"`);
    expect(textOf(withMail)).toContain("Нет доступа? Написать нам");
    const none = html();
    expect(none).not.toContain("mailto:");
    expect(textOf(none)).toContain("Нет доступа? Попросите, чтобы вам подключили телефон.");
  });
});

describe("подтверждение и обработчики", () => {
  const fakeEvent = () => ({ preventDefault: vi.fn() });
  const submit = (over: Partial<PhoneStepProps>) => {
    const p = props(over);
    const e = fakeEvent();
    (PhoneStep(p) as ReactElement<{ onSubmit: (ev: unknown) => void }>).props.onSubmit(e);
    return { p, e };
  };
  it("отправка формы: страница не перезагружается, родитель получает запрос ровно один раз", () => {
    const { p, e } = submit({ phoneText: PHONE });
    expect(e.preventDefault).toHaveBeenCalledTimes(1);
    expect(p.onSubmit).toHaveBeenCalledTimes(1);
  });
  it("пока запрос идёт или вход закрыт — второй запрос не уходит (но страница всё равно не перезагружается)", () => {
    for (const state of [st({ waiting: true }), st({ blockedUntil: NOW + 1000 })]) {
      const { p, e } = submit({ phoneText: PHONE, state });
      expect(p.onSubmit).not.toHaveBeenCalled();
      expect(e.preventDefault).toHaveBeenCalledTimes(1);
    }
  });
  it("вход открыт в срок: на «сейчас» = blockedUntil запрос уходит", () => {
    const until = NOW + 5000;
    expect(submit({ state: st({ blockedUntil: until }), now: until - 1 }).p.onSubmit).not.toHaveBeenCalled();
    expect(submit({ state: st({ blockedUntil: until }), now: until }).p.onSubmit).toHaveBeenCalledTimes(1);
  });
  it("ввод и уход из поля доходят до родителя как есть", () => {
    const p = props();
    const input = find(PhoneStep(p), (e) => e.props.label === "Телефон")!;
    expect(input.props.autoFocus).toBe(true);                                   // на шаге сразу можно печатать
    (input.props.onChange as (v: string) => void)("900");
    (input.props.onBlur as () => void)();
    expect(p.onPhoneChange).toHaveBeenCalledWith("900");
    expect(p.onPhoneBlur).toHaveBeenCalledTimes(1);
  });
  it("«Войти постоянным кодом» зовёт родителя и не отправляет форму; пока идёт ожидание — тоже доступно", () => {
    for (const state of [st(), st({ waiting: true })]) {
      const p = props({ state });
      const btn = find(PhoneStep(p), (e) => e.props.children === "Войти постоянным кодом")!;
      (btn.props.onPress as () => void)();
      expect(p.onPermanent).toHaveBeenCalledTimes(1);
      expect(p.onSubmit).not.toHaveBeenCalled();
    }
  });
  it("кнопка отправки: ожидание — значок и видимая подпись, закрытый вход — неактивна, открытый — обычная", () => {
    const btn = (state: LoginState) => find(tree({ state }), (e) => e.props.type === "submit")!.props;
    expect([btn(st()).isLoading, btn(st()).isDisabled]).toEqual([false, false]);
    expect([btn(st({ waiting: true })).isLoading, btn(st({ waiting: true })).showTextWhileLoading]).toEqual([true, true]);
    expect(btn(st({ blockedUntil: NOW + 1000 })).isDisabled).toBe(true);
    expect(btn(st({ blockedUntil: NOW + 1000 })).isLoading).toBe(false);
  });
});

describe("номер после ухода из поля", () => {
  it("распознанный номер — одним видом «+7 900 123-45-67»; остальное не трогаем", () => {
    for (const raw of ["9001234567", "8 (900) 123-45-67", "+7 900 123-45-67", "8-900-123-45-67", "+79001234567"]) expect(phoneAfterBlur(raw), raw).toBe(PHONE);
    for (const raw of ["", "123", "+7 900 123", "abc", "+7 900 123-45-67 89"]) expect(phoneAfterBlur(raw), raw).toBe(raw);
  });
});

describe("путь по состояниям: подтверждение → ожидание → ответ → возврат на шаг", () => {
  const view = (s: LoginState, now = NOW, phoneText = PHONE) => ({ m: phoneStepModel(s, now), h: html({ state: s, now, phoneText }) });
  it("пустой и неверный номер: запрос не уходит, под полем подсказка, ожидания нет", () => {
    for (const [text, key] of [["   ", "emptyPhone"], ["12345", "badPhone"]] as const) {
      const s = reduceLogin(initialLoginState, { type: "submit-phone", phoneText: text, now: NOW });
      expect(s.waiting).toBe(false);
      expect(view(s, NOW, text).m.error).toBe(LOGIN_ERRORS[key]);
      expect(textOf(view(s, NOW, text).h)).toContain(LOGIN_ERRORS[key]);
    }
  });
  it("верный номер → ожидание → «код ушёл» → «Изменить номер»: на шаге снова поле с тем же номером, без ошибки и без ожидания", () => {
    let s = reduceLogin(initialLoginState, { type: "submit-phone", phoneText: PHONE, now: NOW });
    expect(view(s).m).toMatchObject({ waiting: true, buttonLabel: "Отправляем…" });
    expect(tag(view(s).h, "input")).toMatch(/\sreadonly/i);
    s = reduceLogin(s, { type: "code-sent" });
    expect(s.step).toBe("code");                                                // шаг кода — другой шаг, этот не рисуется
    s = reduceLogin(s, { type: "go", step: "phone" });
    const back = view(s);
    expect(back.m).toMatchObject({ waiting: false, blocked: false, error: null, buttonLabel: "Получить код в Телеграме" });
    expect(attr(tag(back.h, "input"), "value")).toBe(PHONE);
    expect(tag(back.h, "input")).not.toMatch(/\sreadonly/i);
  });
  it("ответ 400 на запрос кода → «Проверьте номер…» под полем, номер на месте", () => {
    let s = reduceLogin(initialLoginState, { type: "submit-phone", phoneText: PHONE, now: NOW });
    s = reduceLogin(s, { type: "failed", status: 400, now: NOW, during: "request" });
    const v = view(s);
    expect([v.m.error, v.m.waiting]).toEqual([LOGIN_ERRORS.badPhone, false]);
    expect(attr(tag(v.h, "input"), "value")).toBe(PHONE);
  });
  it("сбой сети и сервера → «Не получилось…», кнопка снова обычная", () => {
    for (const ev of [{ type: "network-error" }, { type: "failed", status: 500, now: NOW }] as const) {
      const s = reduceLogin(reduceLogin(initialLoginState, { type: "submit-phone", phoneText: PHONE, now: NOW }), ev);
      expect(view(s).m).toMatchObject({ error: LOGIN_ERRORS.server, waiting: false, blocked: false });
    }
  });
  it("429 со сроком 120 с → плашка «…откроется в …», кнопка неактивна; через 120 с вход открыт, плашки нет", () => {
    let s = reduceLogin(reduceLogin(initialLoginState, { type: "submit-phone", phoneText: PHONE, now: NOW }), { type: "failed", status: 429, now: NOW, retryAfterSec: 120 });
    const at = NOW + 120_000;
    expect(view(s).m).toMatchObject({ blocked: true, error: null, plate: `Слишком много попыток. Вход откроется в ${hhmm(at)}.` });
    expect(view(s, at - 1).m.blocked).toBe(true);
    s = reduceLogin(s, { type: "tick", now: at });
    expect(s.blockedUntil).toBeNull();
    expect(view(s, at).m).toMatchObject({ blocked: false, plate: null });
    expect(view(s, at).h.match(/<button\b[^>]*type="submit"[^>]*>/)![0]).not.toMatch(/\sdisabled(=|\s|>)/);
  });
});
