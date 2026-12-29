import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { shiftNote } from "@/lib/subscription/view";
import { invoiceDate, isBusinessDay } from "@/lib/subscription/calendar";

// Z177-n49: (1) «Админ → Счета → Выставить счёт» — одно ядро со «Пополнить» (без второй копии формул, условий и очереди номеров), ручка по правилам «Админ»,
// окно считает через ту же quote/checkBuyer; (2) подпись про перенос счёта подписки на рабочий день — та же invoiceDate, только когда число нерабочее.

const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

describe("Z177-n49 ч.2: подпись «нерабочий день — счёт выставим …»", () => {
  it("5 января 2027 — каникулы: перенос на 11 января", () => {
    expect(isBusinessDay("2027-01-05")).toBe(false);
    expect(shiftNote("2027-01", 5)).toBe("5 января — нерабочий день, счёт выставим 11 января (первый рабочий день)");
  });
  it("суббота и воскресенье (6 и 7 февраля 2027) — перенос на понедельник 8 февраля", () => {
    expect(new Date("2027-02-06T00:00:00Z").getUTCDay()).toBe(6);
    expect(new Date("2027-02-07T00:00:00Z").getUTCDay()).toBe(0);
    expect(shiftNote("2027-02", 6)).toBe("6 февраля — нерабочий день, счёт выставим 8 февраля (первый рабочий день)");
    expect(shiftNote("2027-02-01", 7)).toBe("7 февраля — нерабочий день, счёт выставим 8 февраля (первый рабочий день)");
  });
  it("обычный рабочий день (среда 10 февраля 2027) — строки нет", () => {
    expect(isBusinessDay("2027-02-10")).toBe(true);
    expect(shiftNote("2027-02", 10)).toBeNull();
  });
  it("строка ровно тогда, когда invoiceDate ≠ выбранной дате; кривые входы — null", () => {
    for (let d = 1; d <= 28; d++) {
      const want = `2027-05-${String(d).padStart(2, "0")}`;
      expect(shiftNote("2027-05", d) === null).toBe(invoiceDate("2027-05-01", d) === want);
    }
    expect(shiftNote("", 5)).toBeNull();
    expect(shiftNote("2027-01", 0)).toBeNull();
    expect(shiftNote("2027-01", 31)).toBeNull();
  });
  it("показ: «Админ → Подписки» (оформить и изменить) и кабинет «Подписка» берут shiftNote, своей проверки выходных нет", () => {
    const admin = src("components/lk/PodpiskiAdmin.tsx");
    const lk = src("components/lk/PodpiskaView.tsx");
    expect(admin.match(/data-testid="perenos-scheta"/g)?.length).toBe(2);
    expect(lk.match(/data-testid="perenos-scheta"/g)?.length).toBe(1);
    for (const s of [admin, lk, src("lib/subscription/view.ts")]) {
      expect(s).not.toMatch(/getUTCDay|getDay\(|kalendar\.json/);   // календарь — только в lib/subscription/calendar.ts
    }
    expect(src("lib/subscription/view.ts")).toMatch(/invoiceDate\(/);
    // телефон 375: длинное название партнёра не раздвигает форму «Оформить подписку» (было 805 px при экране 375)
    expect(admin).toMatch(/<NativeSelect label="Партнёр" selectClassName="w-full min-w-0 truncate pr-9"/);
  });
});

describe("Z177-n49 ч.1: «Выставить счёт» — одно ядро со «Пополнить»", () => {
  const limit = src("lib/lk/limit.ts");
  it("одна очередь номеров, одна вставка счёта, одно условие договора, один расчёт — в ядре issueTopup", () => {
    expect(limit.match(/nextval\('partner_invoice_seq'\)/g)?.length).toBe(1);
    expect(limit.match(/insert into partner_topup_requests/g)?.length).toBe(1);
    expect(limit.match(/dogovorOf\(own\[0\]/g)?.length).toBe(1);
    expect(limit.match(/TOPUP_REPLAY_SEC\}/g)?.length).toBe(1);
    const req = limit.slice(limit.indexOf("export async function requestTopup"), limit.indexOf("export async function adminIssueTopup"));
    const adm = limit.slice(limit.indexOf("export async function adminIssueTopup"), limit.indexOf("type Issuer"));
    expect(req).toMatch(/issueTopup\(partnerId, \{ staffId \}/);
    expect(adm).toMatch(/issueTopup\(partnerId, \{ actor \}/);
    expect(adm).not.toMatch(/tgSend/);   // администратор выставил сам — письма в служебный бот нет
    expect(req).toMatch(/tgSend/);
  });
  it("ручка: вход «Админ» раньше дела, чужой Origin, частота как у /api/lk/limit/request (5 за 10 минут на партнёра)", () => {
    const r = src("app/api/admin/scheta/issue/route.ts");
    const lk = src("app/api/lk/limit/request/route.ts");
    for (const m of ["GET", "POST"]) {
      const body = r.slice(r.indexOf(`export async function ${m}`));
      expect(body.indexOf("isAdminRequest(")).toBeGreaterThan(-1);
      expect(body.indexOf("isAdminRequest(")).toBeLessThan(body.search(/adminIssueTopup\(|issueOptions\(/));
    }
    expect(r).toMatch(/foreignOrigin\(req\)/);
    expect(r).toMatch(/adminActorOfRequest\(req\)/);
    expect(lk).toMatch(/limit: 5, windowSec: 600/);
    expect(r).toMatch(/key: `admin-topup:\$\{partnerId\}`, limit: 5, windowSec: 600/);
    expect(src("app/api/admin/scheta/[id]/pdf/route.ts")).toMatch(/isAdminRequest\(req\)/);
  });
  it("окно: расчёт — quote, проверка — checkBuyer, без договора «Выставить» неактивна с подписью; предупреждение о прежнем счёте", () => {
    const d = src("components/lk/IssueInvoiceDialog.tsx");
    expect(d).toMatch(/quote\(qty\)/);
    expect(d).toMatch(/checkBuyer\(\{ name, inn, kpp \}\)/);
    expect(d).not.toMatch(/unitPrice|pakety\.json/);   // формулы цены — только в quote
    expect(d).toMatch(/Сначала внесите договор: Партнёры → карточка → Пакет/);
    expect(d).toMatch(/isDisabled=\{!p \|\| noContract \|\| qty === null\}/);
    expect(d).toMatch(/У партнёра уже есть неоплаченный счёт № \{p\.openNo\} — новый заменит его\./);
    expect(d).toMatch(/Договор не внесён/);
    expect(d).toMatch(/считает сервер по ступени объёма/);
    expect(d).toMatch(/adminInvoiceUrl/);
  });
  it("«Счета»: кнопка над таблицей и на ПК, и на телефоне (не внутри md:hidden / hidden md:block); строка «выставил администратор»", () => {
    const s = src("components/lk/SchetaView.tsx");
    const btn = s.indexOf('data-testid="vystavit-schet"');
    expect(btn).toBeGreaterThan(-1);
    expect(btn).toBeLessThan(s.indexOf("const items = data.items"));   // в шапке, общей для обоих видов
    expect(s).toMatch(/<IssueInvoiceDialog/);
    expect(s).toMatch(/выставил администратор/);
    expect(src("lib/admin/nachisleniya.ts")).toMatch(/\(r\.staff_id is null\) as by_admin/);
  });
  it("правила кабинета: новые ручки — в caddy/rem-lab-matrix.json и caddy/ruapi-paths.json", () => {
    const m = src("caddy/rem-lab-matrix.json");
    expect(m).toMatch(/"method": "POST", "path": "\/api\/admin\/scheta\/issue"/);
    expect(m).toMatch(/"method": "GET", "path": "\/api\/admin\/scheta\/issue"/);
    expect(m).toMatch(/"method": "GET", "path": "\/api\/admin\/scheta\/abc\/pdf"/);
    const r = JSON.parse(src("caddy/ruapi-paths.json")) as { routes?: Record<string, unknown> } & Record<string, unknown>;
    const routes = (r.routes ?? r) as Record<string, Record<string, string>>;
    expect(Object.keys(routes["app/api/admin/scheta/issue"] ?? {}).sort()).toEqual(["GET", "POST"]);
    expect(Object.keys(routes["app/api/admin/scheta/[id]/pdf"] ?? {})).toEqual(["GET"]);
  });
});
