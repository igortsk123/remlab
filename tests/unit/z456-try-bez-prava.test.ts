// Z456 (находка a4 по Z442, В2.1): агент без флага «/try» на /try при входе видел ФОРМУ, отказ приходил только 403 после выбора файла.
// Теперь: вошёл и права создавать нет (бухгалтер, агент без «/try») — сразу «Нет права создавать задания»; админ и агент с правом — форма как была.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AgentGate } from "@/components/trial/AgentGate";
import { can } from "@/lib/access/roles";
import { tryScreen } from "@/lib/trial/agent-screen";

(globalThis as { React?: unknown }).React = React;

const src = (p: string): string => readFileSync(join(process.cwd(), p), "utf8");

describe("Z456: tryScreen — агент без права «/try»", () => {
  const agentNo = { role: "agent" as const, canTry: false };
  const agentYes = { role: "agent" as const, canTry: true };
  const adminDb = { role: "admin" as const, canTry: false };      // в базе у админа canTry всегда false (`lib/lk/auth.ts`: role === "agent" && can_try) — по нему экран решать нельзя
  const acc = { role: "accountant" as const, canTry: false };

  it("агент без права: «нет права» при любом остатке (раньше остатка), форма не показана", () => {
    for (const rest of [null, 0, -1, 1, 5]) expect(tryScreen(true, agentNo, rest)).toBe("noright");
  });

  it("агент с правом: форма; остаток 0 — «пакет закончился» для агента (порядок K02 не сломан)", () => {
    expect(tryScreen(true, agentYes, null)).toBe("form");
    expect(tryScreen(true, agentYes, 5)).toBe("form");
    expect(tryScreen(true, agentYes, 0)).toBe("limit-other");
  });

  it("администратор: форма или «пополните лимит», флаг canTry=false из базы ему не мешает", () => {
    expect(tryScreen(true, adminDb, null)).toBe("form");
    expect(tryScreen(true, adminDb, 3)).toBe("form");
    expect(tryScreen(true, adminDb, 0)).toBe("limit-admin");
  });

  it("бухгалтер — как прежде «нет права»; без флага в данных агента (старый вызов) — как прежде", () => {
    expect(tryScreen(true, acc, 0)).toBe("noright");
    expect(tryScreen(true, { role: "agent" }, 0)).toBe("limit-other");
    expect(tryScreen(true, { role: "agent" }, 2)).toBe("form");
  });

  it("не вошёл и вход выключен — как было, флаг не важен", () => {
    expect(tryScreen(true, null, 0)).toBe("login");
    expect(tryScreen(false, agentNo, 0)).toBe("form");
    expect(tryScreen(false, null, null)).toBe("form");
  });

  it("совпадает с таблицей прав сайта: экран «нет права» ⇔ у входящего нет plans.create.try", () => {
    const rows = [
      { role: "admin" as const, canTry: false }, { role: "accountant" as const, canTry: false },
      { role: "agent" as const, canTry: false }, { role: "agent" as const, canTry: true },
    ];
    for (const r of rows) {
      const noRight = !can({ role: r.role, staffId: 1, canTry: r.canTry, canApi: false }, "plans.create.try");
      expect(tryScreen(true, r, null) === "noright").toBe(noRight);
    }
  });

  it("экран отказа тот же, что у бухгалтера: «Нет права создавать задания», без формы и без кнопки входа", () => {
    const html = renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "noright" }));
    expect(html).toContain("Нет права создавать задания");
    expect(html).not.toContain('type="file"');
    expect(html).not.toContain("try-login-button");
  });
});

describe("Z456: страница и актёр передают флаг", () => {
  it("toActor кладёт canTry из входа (иначе экран не узнает о флаге)", () => {
    const a = src("lib/trial/agent-actor.ts");
    expect(a).toContain("canTry: boolean }): AgentActor");
    expect(a).toContain("canTry: p.canTry");
  });
  it("страница: «нет права» берётся из tryScreen, остаток спрашивается только когда форма ещё возможна; порядок экранов — остановлена, вход, нет права, лимит, форма", () => {
    const p = src("app/try/page.tsx");
    expect(p).toContain('const first = tryScreen(login, actor, null);');
    expect(p).toContain('first === "form" && actor ? tryScreen(login, actor, await companyRemaining(actor.partnerId)) : first');
    const order = ['kind="stopped"', 'kind="login"', 'kind="noright"', "kind={screen}", "<LandingHero"].map((s) => p.indexOf(s));
    expect(order.every((i) => i > 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(p).not.toContain('actor?.role === "accountant"');
  });
  it("серверный отказ остаётся (ручка проверяет сама, экрану не верит)", () => {
    expect(src("app/api/trial/route.ts")).toContain('if (!can(p, "plans.create.try")) return fail(403, "forbidden_perm");');
  });
});
