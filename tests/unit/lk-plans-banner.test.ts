// Z1976: красная полоса «Пакет закончился» на «Заданиях» — что видит кто (находка Z545-s2): у агента нет экрана «Лимит» → просьба к администратору и БЕЗ кнопки;
// у администратора без договора «Пополнить» неактивна, как на самом «Лимите».
import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Banner } from "@/components/lk/PlansView";
import { homeOf, permsOf, type ActorLite } from "@/lib/access/roles";
import { NO_CONTRACT_TEXT } from "@/lib/lk/limit-view";
import { bannerAction } from "@/lib/lk/plans-view";

// PlansView.tsx собран «классическим» JSX: ему нужен глобальный React (так же в tests/unit/lk-d1-krug3.test.ts).
(globalThis as { React?: unknown }).React = React;

const actor = (role: ActorLite["role"], extra: Partial<ActorLite> = {}): ActorLite => ({ role, staffId: 7, canTry: true, canApi: false, readOnly: false, ...extra });
const admin = permsOf(actor("admin"));
const accountant = permsOf(actor("accountant"));
const agent = permsOf(actor("agent"));
const companyKey = permsOf(actor("company_key", { staffId: null }));

describe("«Пакет закончился» на «Заданиях»: правило по ролям", () => {
  it("агент: просьба к администратору, кнопки нет — и с договором, и без", () => {
    expect(bannerAction(agent, false)).toBe("ask-admin");
    expect(bannerAction(agent, true)).toBe("ask-admin");
  });
  it("администратор с договором: кнопка «Пополнить пакет» ведёт на «Лимит»", () => {
    expect(bannerAction(admin, false)).toBe("topup");
  });
  it("администратор без договора: кнопка неактивна, как на «Лимите»", () => {
    expect(bannerAction(admin, true)).toBe("topup-blocked");
  });
  it("бухгалтер (у него «Лимит» — домашний экран): то же, что у администратора", () => {
    expect(bannerAction(accountant, false)).toBe("topup");
    expect(bannerAction(accountant, true)).toBe("topup-blocked");
    expect(homeOf(actor("accountant"))).toBe("/lk/limit");
  });
  it("ключ компании (есть finance.view): как у администратора", () => {
    expect(bannerAction(companyKey, false)).toBe("topup");
  });
  it("кнопка есть ровно там, где есть экран «Лимит»: право finance.view ⇔ не «ask-admin»", () => {
    for (const perms of [admin, accountant, agent, companyKey]) {
      expect(bannerAction(perms, false) !== "ask-admin").toBe(perms.includes("finance.view"));
    }
  });
});

describe("Экран берёт решение у bannerAction, а не считает своё", () => {
  const view = readFileSync("components/lk/PlansView.tsx", "utf8");
  it("Banner получает права и признак договора и зовёт bannerAction", () => {
    expect(view).toMatch(/function Banner\(\{ perms, needContract \}/);
    expect(view).toContain("bannerAction(perms, needContract)");
  });
  it("обе полосы (пустой список и список) передают права и needContract с сервера", () => {
    expect(view.match(/<Banner perms=\{perms\} needContract=\{data\.needContract\} \/>/g)?.length).toBe(2);
    expect(view).not.toMatch(/<Banner \/>/);
  });
  it("кнопка «Пополнить пакет» — только в ветках topup и topup-blocked; в ask-admin её нет", () => {
    expect(view).toContain('action === "topup" && <Button');
    expect(view).toContain('action === "topup-blocked" && <Button size="sm" color="primary" isDisabled');
    expect(view).toContain("Попросите администратора компании пополнить пакет");
  });
  it("подпись про договор — тот же NO_CONTRACT_TEXT, что на «Лимите»", () => {
    expect(view).toContain("NO_CONTRACT_TEXT.ru");
  });
});

// Настоящая отрисовка полосы (не чтение исходника): кому что показано, а не «строка есть в файле» (возврат приёмки c6, выжили поломки C3/C4/C5).
describe("Полоса «Пакет закончился» нарисована: что видит агент, администратор с договором и без договора", () => {
  // без значений class: в стилях кнопки слово «disabled» есть всегда (disabled:…), смотрим только на настоящие атрибуты
  const draw = (perms: ReturnType<typeof permsOf>, needContract: boolean): string => renderToStaticMarkup(createElement(Banner, { perms, needContract })).replace(/ class="[^"]*"/g, "");
  const ASK = "Попросите администратора компании пополнить пакет";
  const CONTRACT = NO_CONTRACT_TEXT.ru;

  it("агент: просьба к администратору, ни кнопки, ни ссылки; подписи про договор нет — и с договором, и без", () => {
    for (const needContract of [false, true]) {
      const h = draw(agent, needContract);
      expect(h, `needContract=${needContract}`).toContain(ASK);
      expect(h).toContain('data-action="ask-admin"');
      expect(h).not.toContain("Пополнить пакет");
      expect(h).not.toMatch(/<a[\s>]|<button[\s>]|href=/);
      expect(h).not.toContain(CONTRACT);
      expect(h).not.toContain("lk-nuzhen-dogovor");
    }
  });

  it("администратор с договором: кнопка «Пополнить пакет» — ссылка ровно на «Лимит», активная; просьбы к администратору и подписи про договор нет", () => {
    const h = draw(admin, false);
    expect(h).toContain('data-action="topup"');
    expect(h).toMatch(/<a[^>]*href="\/lk\/limit"[^>]*>[\s\S]*Пополнить пакет/);
    expect(h).not.toContain("/lk/plans");
    expect(h).not.toMatch(/disabled/i);
    expect(h).toContain("Чтобы продолжить, пополните пакет");
    expect(h).not.toContain(ASK);
    expect(h).not.toContain(CONTRACT);
    expect(h).not.toContain("lk-nuzhen-dogovor");
  });

  it("администратор без договора: кнопка есть, но неактивна и без ссылки; подпись про договор (тот же текст, что на «Лимите») на месте; просьбы к администратору нет", () => {
    const h = draw(admin, true);
    expect(h).toContain('data-action="topup-blocked"');
    expect(h).toMatch(/<button[^>]*disabled[^>]*>[\s\S]*Пополнить пакет/);
    expect(h).not.toMatch(/href=/);
    expect(h).toContain(CONTRACT);
    expect(h).toContain("lk-nuzhen-dogovor");
    expect(h).toContain("Чтобы продолжить, пополните пакет");
    expect(h).not.toContain(ASK);
  });

  it("бухгалтер и ключ компании видят то же, что администратор (у них есть «Лимит»); при договоре — ссылка на «Лимит»", () => {
    for (const perms of [accountant, companyKey]) {
      expect(draw(perms, false)).toContain('href="/lk/limit"');
      expect(draw(perms, true)).toContain(CONTRACT);
      expect(draw(perms, false)).not.toContain(ASK);
    }
  });

  it("три вида полосы различаются между собой (агент / с договором / без договора)", () => {
    const v = new Set([draw(agent, false), draw(admin, false), draw(admin, true)]);
    expect(v.size).toBe(3);
  });
});

describe("Сервер: «договора нет» считается тем же dogovorOf, что на «Лимите»", () => {
  const src = readFileSync("lib/lk/plans.ts", "utf8");
  it("needContract в ответе списка", () => {
    expect(src).toContain("needContract: dogovorOf(own[0]?.contract_no, own[0]?.contract_date) === null");
  });
});
