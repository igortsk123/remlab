// Z1976: красная полоса «Пакет закончился» на «Заданиях» — что видит кто (находка Z545-s2): у агента нет экрана «Лимит» → просьба к администратору и БЕЗ кнопки;
// у администратора без договора «Пополнить» неактивна, как на самом «Лимите».
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { homeOf, permsOf, type ActorLite } from "@/lib/access/roles";
import { bannerAction } from "@/lib/lk/plans-view";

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

describe("Сервер: «договора нет» считается тем же dogovorOf, что на «Лимите»", () => {
  const src = readFileSync("lib/lk/plans.ts", "utf8");
  it("needContract в ответе списка", () => {
    expect(src).toContain("needContract: dogovorOf(own[0]?.contract_no, own[0]?.contract_date) === null");
  });
});
