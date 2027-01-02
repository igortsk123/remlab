// Z177 · зона Г: экран /try для вошедшего агента — тексты отказов, номер отправки (`clientRef`), экран «войдите» и «нет права»; выключено — форма прежняя.
import { renderToStaticMarkup } from "react-dom/server";
import React, { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { AgentGate } from "@/components/trial/AgentGate";
import { AGENT_UPLOAD_ERRORS, agentUploadError, newClientRef } from "@/components/trial/agent-text";
import { LandingHero } from "@/components/trial/LandingHero";

(globalThis as { React?: unknown }).React = React;                                       // JSX классического вида, как в других тестах страниц
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => undefined }) }));

describe("Z177 Г: /try для вошедшего", () => {
  it("номер отправки подходит под правило зоны В [A-Za-z0-9_-]{8,40} и каждый раз новый", () => {
    const a = newClientRef();
    expect(a).toMatch(/^[A-Za-z0-9_-]{8,40}$/);
    expect(newClientRef()).not.toBe(a);
    expect(newClientRef((n) => new Uint8Array(n).fill(0))).toBe("A".repeat(22));        // источник случайности подменяется (проверяемо)
  });

  it("тексты отказов: каждый код — по-русски и по-английски, без «ошибка 402» и без кодов; чужой код — null (форма берёт обычный текст)", () => {
    for (const code of Object.keys(AGENT_UPLOAD_ERRORS)) {
      for (const lang of ["ru", "en"] as const) {
        const t = agentUploadError(code, lang)!;
        expect(t.length).toBeGreaterThan(15);
        expect(t).not.toMatch(/[a-z]+_[a-z]+/);                                   // кода вида limit_exhausted в тексте нет
        expect(t).not.toMatch(/\b(40[0-9]|429|50[0-9])\b/);
      }
    }
    expect(agentUploadError("login_required", "ru")).toContain("Войдите");
    expect(agentUploadError("limit_exhausted", "en")).toContain("No generations left");
    expect(agentUploadError("rate_limited", "ru")).toBeNull();
    expect(agentUploadError(undefined, "ru")).toBeNull();
    expect(agentUploadError("constructor", "ru")).toBeNull();                              // не берём свойства прототипа
  });

  it("не вошёл: вместо формы — «Войдите в кабинет» и кнопка на вход с возвратом на /try; формы загрузки нет", () => {
    const html = renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "login" }));
    expect(html).toContain("Войдите в кабинет");
    expect(html).toContain('href="/lk/vhod?next=%2Ftry%3Flang%3Dru"');   // Z2629: язык не теряется на пути через вход
    expect(html).not.toContain('type="file"');
    expect(renderToStaticMarkup(createElement(AgentGate, { lang: "en", kind: "login" }))).toContain("Sign in");
  });

  it("бухгалтер: «нет права», без кнопки входа и без формы", () => {
    const html = renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "noright" }));
    expect(html).toContain("Нет права создавать задания");
    expect(html).not.toContain("try-login-button");
    expect(html).not.toContain('type="file"');
  });

  it("вошёл: форма загрузки на месте; выключено (signedIn не задан) — та же разметка, что и с signedIn=false", () => {
    const on = renderToStaticMarkup(createElement(LandingHero, { lang: "ru", signedIn: true }));
    const off = renderToStaticMarkup(createElement(LandingHero, { lang: "ru" }));
    expect(on).toContain('type="file"');
    expect(on).toBe(off);                                                                  // clientRef уходит только в запросе, разметка не меняется
    expect(off).toContain('data-testid="try-example"');
  });
});
