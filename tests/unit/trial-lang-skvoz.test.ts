import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AgentGate } from "@/components/trial/AgentGate";
import { safeNext } from "@/lib/lk/next";
import { withLang } from "@/lib/trial/i18n";
import { checkHref, startHref } from "@/lib/trial/owner-check";

// Z2629 (находки 1–3 аудита Z2605): английский язык /try не теряется на дорогах «вход → /try», «загрузка → проверка владельца → снова загрузка».
(globalThis as { React?: unknown }).React = React;
const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");
const OWN = "o".repeat(32);
const K = "k".repeat(22);

describe("EN идёт сквозь вход, проверку и возврат", () => {
  it("находка 1: кнопка «Войти» на EN-/try ведёт на вход с next=/try?lang=en, и вход этот адрес принимает", () => {
    const html = renderToStaticMarkup(createElement(AgentGate, { lang: "en", kind: "login" }));
    const href = /href="([^"]*\/lk\/vhod[^"]*)"/.exec(html)?.[1];
    expect(href).toBe(`/lk/vhod?next=${encodeURIComponent("/try?lang=en")}`);
    const next = new URL(href!.replace(/&amp;/g, "&"), "http://x.invalid").searchParams.get("next");
    expect(next).toBe("/try?lang=en");
    expect(safeNext(next)).toBe("/try?lang=en");          // после входа вернёт именно на английский /try
  });

  it("находка 1: по-русски кнопка ведёт на /try?lang=ru (язык всегда назван явно)", () => {
    const html = renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "login" }));
    expect(html).toContain(`next=${encodeURIComponent("/try?lang=ru")}`);
  });

  it("находка 2: возврат с проверки владельца — на тот же язык, без жёсткого ru", () => {
    expect(startHref(OWN, "en")).toBe(`/try?lang=en&o=${OWN}`);
    expect(startHref(OWN, "ru")).toBe(`/try?lang=ru&o=${OWN}`);
    expect(startHref(OWN)).toBe(`/try?lang=ru&o=${OWN}`);   // прежний вызов без языка — как раньше
  });

  it("находка 3: переход на экран проверки несёт язык; без языка адрес прежний", () => {
    expect(checkHref("id1", OWN, K, "en")).toBe(`/try/id1/check?o=${OWN}&k=${K}&lang=en`);
    expect(checkHref("id1", OWN, null, "en")).toBe(`/try/id1/check?o=${OWN}&lang=en`);
    expect(checkHref("id1", OWN, K)).toBe(`/try/id1/check?o=${OWN}&k=${K}`);
    expect(checkHref("id1", OWN, "bad", "ru")).toBe(`/try/id1/check?o=${OWN}&lang=ru`);
  });

  it("сквозной путь: EN → проверка (?lang=en) → «Отправить» → /try?lang=en, язык один на всём пути", () => {
    const check = checkHref("id1", OWN, K, "en");
    const lang = new URL(check, "http://x.invalid").searchParams.get("lang");
    expect(lang).toBe("en");
    const back = startHref(OWN, lang === "en" ? "en" : "ru");
    expect(new URL(back, "http://x.invalid").searchParams.get("lang")).toBe("en");
    expect(withLang("/try", "en")).toBe("/try?lang=en");   // общий помощник тот же, что у входа
  });

  it("вызовы в компонентах передают язык (не откатили)", () => {
    expect(read("components/trial/TrialResult.tsx")).toContain("checkHref(id, o, k, lang)");
    expect(read("components/trial/OwnerCheck.tsx")).toContain("startHref(o, lang)");
    expect(read("components/trial/AgentGate.tsx")).toContain('withLang("/try", lang)');
  });
});
