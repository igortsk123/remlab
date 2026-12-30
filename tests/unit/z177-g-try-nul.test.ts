// Z177 · зона Г (K02): /try при остатке пакета 0 — форма недоступна, сказано простыми словами, что делать; роли и флаги входа.
import { renderToStaticMarkup } from "react-dom/server";
import React, { createElement } from "react";
import { describe, expect, it } from "vitest";
import { AgentGate } from "@/components/trial/AgentGate";
import { tryScreen } from "@/lib/trial/agent-screen";

(globalThis as { React?: unknown }).React = React;

describe("Z177 Г K02: экран /try по остатку и роли", () => {
  const admin = { role: "admin" as const };
  const agent = { role: "agent" as const };
  const acc = { role: "accountant" as const };

  it("таблица: вход выключен — всегда прежний экран (даже при нуле); не вошёл — вход; бухгалтер — нет права; ноль — по ролям; не 0 и неизвестно — форма", () => {
    expect(tryScreen(false, null, 0)).toBe("form");
    expect(tryScreen(false, admin, 0)).toBe("form");
    expect(tryScreen(true, null, 0)).toBe("login");
    expect(tryScreen(true, acc, 0)).toBe("noright");
    expect(tryScreen(true, admin, 0)).toBe("limit-admin");
    expect(tryScreen(true, agent, 0)).toBe("limit-other");
    expect(tryScreen(true, agent, -1)).toBe("limit-other");
    expect(tryScreen(true, admin, 1)).toBe("form");
    expect(tryScreen(true, agent, 5)).toBe("form");
    expect(tryScreen(true, admin, null)).toBe("form");
  });

  it("админ при нуле: «пополните лимит в кабинете» и кнопка на /lk/limit, формы загрузки нет", () => {
    for (const lang of ["ru", "en"] as const) {
      const html = renderToStaticMarkup(createElement(AgentGate, { lang, kind: "limit-admin" }));
      expect(html).toContain('data-testid="try-limit"');
      expect(html).toContain('href="/lk/limit"');
      expect(html).not.toContain('type="file"');
    }
    const ru = renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "limit-admin" }));
    expect(ru).toMatch(/Пополните лимит в кабинете/);
    expect(ru).toMatch(/Пакет планировок закончился/);
  });

  it("агент и бухгалтер-вид при нуле: «обратитесь к администратору компании», без кнопки и без формы; кодов и «402» нет", () => {
    for (const lang of ["ru", "en"] as const) {
      const html = renderToStaticMarkup(createElement(AgentGate, { lang, kind: "limit-other" }));
      expect(html).toContain('data-testid="try-limit"');
      expect(html).not.toContain("try-limit-button");
      expect(html).not.toContain('type="file"');
      expect(html).not.toMatch(/limit_exhausted|\b402\b/);
    }
    expect(renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "limit-other" }))).toMatch(/Обратитесь к администратору компании/);
  });
});
