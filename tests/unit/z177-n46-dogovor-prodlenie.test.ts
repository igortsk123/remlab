import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z177-n46 (директор 29.12), без базы. 1) Нет договора — «Пополнить» неактивна ЗАРАНЕЕ, с подписью «Счёт выставим после договора…»;
// признак `needContract` считает сервер тем же `dogovorOf`, по которому отказывает no_contract (второй копии условия нет); письмо об остатке — то же.
// 2) Личный ключ агента не продлевает тур: право plans.extend из `lib/access/roles.ts`. Поведение на базе — lk-limit-db (G1) и access-db (n46).
(globalThis as { React?: unknown }).React = React;
const { TopupButton, NoContractNote } = await import("@/components/lk/LimitView");
const { NO_CONTRACT_TEXT } = await import("@/lib/lk/limit-view");
const { limitMail } = await import("@/lib/partner-api/limit-mail");
const { can } = await import("@/lib/access/roles");
const { PARTNER_API_ERRORS } = await import("@/contracts/partner-api");
const src = (f: string) => readFileSync(f, "utf8");
const noop = () => undefined;

describe("n46-1: без договора «Пополнить» неактивна заранее", () => {
  it("подпись RU/EN — точный текст директора", () => {
    expect(NO_CONTRACT_TEXT).toEqual({
      ru: "Счёт выставим после договора — обратитесь к менеджеру.",
      en: "We’ll issue an invoice once the contract is signed — please contact your manager.",
    });
  });

  it("кнопка: нет договора — disabled, есть — активна; подпись под кнопкой", () => {
    const off = renderToStaticMarkup(createElement(TopupButton, { needContract: true, onPress: noop }));
    const on = renderToStaticMarkup(createElement(TopupButton, { needContract: false, onPress: noop }));
    expect(off).toContain("Пополнить");
    expect(off).toMatch(/<button[^>]*\sdisabled=""/);
    expect(on).toContain("Пополнить");
    expect(on).not.toMatch(/<button[^>]*\sdisabled=""/);
    const note = renderToStaticMarkup(createElement(NoContractNote, {}));
    expect(note).toContain(NO_CONTRACT_TEXT.ru);
    expect(note).toContain('data-testid="lk-nuzhen-dogovor"');
  });

  it("одно условие: needContract и отказ requestTopup — оба через dogovorOf; на экране все «Пополнить» — одна кнопка TopupButton", () => {
    const lim = src("lib/lk/limit.ts");
    expect(lim).toMatch(/needContract: dogovorOf\(p\.contract_no, p\.contract_date\) === null/);
    expect(lim).toMatch(/const dogovor = dogovorOf\(own\[0\]\.contract_no, own\[0\]\.contract_date\);/);
    expect(lim).not.toMatch(/needContract:[^\n]*contract_no\s*(===|!==|\?\?|\|\|)/);   // не своя проверка номера рядом с dogovorOf
    const view = src("components/lk/LimitView.tsx");
    expect(view.match(/>\s*Пополнить\s*</g)?.length).toBe(1);   // текст «Пополнить» — только внутри TopupButton
    expect(view.match(/<TopupButton /g)?.length).toBe(3);         // шапка, полоса «мало/закончился», низ на телефоне
    expect(view).toContain("<Prices onPick={setDialog} disabled={d.needContract} />");
    expect(view).toContain('Цена фиксируется на весь пакет.{" "}');   // пробел перед второй фразой (JSX не ставит его между текстом и выражением)
  });

  it("письмо об остатке: без договора — «после договора, к менеджеру», без «оформите Пакет»; с договором — как раньше", () => {
    for (const type of ["limit.low", "limit.exhausted"] as const) {
      const no = limitMail(type, "Тест", 3, 10, undefined, true).text;
      const yes = limitMail(type, "Тест", 3, 10, undefined, false).text;
      expect(no).toContain(NO_CONTRACT_TEXT.ru);
      expect(no).not.toContain("оформите Пакет");
      expect(yes).not.toContain(NO_CONTRACT_TEXT.ru);
    }
    expect(limitMail("limit.low", "Тест", 3, 10).text).toContain("ответьте на это письмо или оформите Пакет в кабинете");
    expect(src("lib/partner-api/limit-mail.ts")).toContain("dogovorOf(d.contract_no, d.contract_date) === null");
  });

  it("«Как завести партнёра»: шаг 2 — «Внести номер договора» сразу после «Добавить партнёра», без «только платному»", () => {
    const t = src("components/lk/ZavestiPartneraView.tsx");
    const i1 = t.indexOf('title: "Добавить партнёра"'), i2 = t.indexOf('title: "Внести номер договора"');
    expect(i1).toBeGreaterThan(0);
    expect(i2).toBeGreaterThan(i1);
    expect(t.slice(i1 + 10, i2)).not.toContain('title: "');   // между ними других шагов нет
    expect(t).not.toMatch(/только платному/);
    expect(t.slice(i2, i2 + 800)).toContain("Счёт выставим после договора");
  });
});

describe("n46-2: личный ключ агента не продлевает", () => {
  it("право plans.extend — из roles.ts: агент и бухгалтер — нет, ключ компании и администратор — да", () => {
    const a = (role: "admin" | "accountant" | "agent" | "company_key") => ({ role, staffId: role === "company_key" ? null : 1, canTry: true, canApi: true });
    expect(can(a("agent"), "plans.extend")).toBe(false);
    expect(can(a("accountant"), "plans.extend")).toBe(false);
    expect(can(a("company_key"), "plans.extend")).toBe(true);
    expect(can(a("admin"), "plans.extend")).toBe(true);
  });

  it("ручка продления проверяет право до тела и списания; остановленной компании — прежний company_stopped", () => {
    const t = src("app/api/partner/v1/plans/[id]/extend/route.ts");
    const perm = t.indexOf('if (!can(who.actor, "plans.extend")) return papiFail(403, "forbidden_perm");');
    expect(perm).toBeGreaterThan(0);
    expect(t.indexOf('if (who.actor.readOnly) return papiFail(403, "company_stopped");')).toBeLessThan(perm);
    expect(perm).toBeLessThan(t.indexOf("await req.text()"));
    expect(perm).toBeLessThan(t.indexOf("extendTour("));
  });

  it("фраза forbidden_perm и README называют продление личным ключом", () => {
    expect(PARTNER_API_ERRORS.forbidden_perm).toContain("личный ключ сотрудника без права «продлевать» — нет");
    const md = src("docs/partner-api-v1/README.md");
    expect(md).toContain("личный ключ сотрудника без права «продлевать» (агента) получает `403 forbidden_perm`");
    expect(md).toContain("`POST /plans/{id}/extend` по личному ключу сотрудника без права «продлевать»");
  });
});
