import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement, type ComponentProps } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LkShell } from "@/components/lk/Shell";
import { adminItemsFor, adminSectionsFor, lkItemsFor, LK_ITEMS, ADMIN_ITEMS, PROVERKA_ITEM } from "@/components/lk/menu";
import { permsOf } from "@/lib/access/roles";
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { limitText, planirovok } from "@/lib/lk/api-proverka-text";

// Z177-n43: «Проверка подключения» кабинета — только тест-сайт. Без `LK_API_PROVERKA=1` страница и все ручки — 404, пункта меню нет ни у партнёра, ни у владельца.
// Без базы: выключатель решает раньше входа; с выключателем и без входа — 401. Права, деньги и ключ — `lk-api-proverka-db.test.ts` (настоящая Postgres).

(globalThis as { React?: unknown }).React = React;   // vitest собирает .tsx классическим JSX (как в a15-obhod-toc.test.ts)

vi.mock("next/navigation", () => ({
  notFound: () => { throw new Error("NEXT_NOT_FOUND"); },
  redirect: (to: string) => { throw new Error(`NEXT_REDIRECT ${to}`); },
  usePathname: () => "/lk/api-proverka",
}));

const ROUTES = {
  limit: () => import("@/app/api/lk/api-proverka/limit/route").then((m) => m.GET(new Request("https://x.test/api/lk/api-proverka/limit"))),
  status: () => import("@/app/api/lk/api-proverka/status/route").then((m) => m.GET(new Request("https://x.test/api/lk/api-proverka/status?id=abc"))),
  plans: () => import("@/app/api/lk/api-proverka/plans/route").then((m) => m.POST(new Request("https://x.test/api/lk/api-proverka/plans", { method: "POST", body: new FormData() }))),
};
const admin = permsOf({ role: "admin", staffId: 1, canTry: false, canApi: false });
const accountant = permsOf({ role: "accountant", staffId: 2, canTry: false, canApi: false });
const agent = permsOf({ role: "agent", staffId: 3, canTry: true, canApi: true });
const labels = (xs: { label: string }[]) => xs.map((i) => i.label);

afterEach(() => { vi.unstubAllEnvs(); });

describe("Z177-n43: выключатель LK_API_PROVERKA", () => {
  it("одна функция: только точное «1»", () => {
    expect(lkApiProverkaOn({})).toBe(false);
    expect(lkApiProverkaOn({ LK_API_PROVERKA: "0" })).toBe(false);
    expect(lkApiProverkaOn({ LK_API_PROVERKA: "true" })).toBe(false);
    expect(lkApiProverkaOn({ LK_API_PROVERKA: "1" })).toBe(true);
  });

  it("не задан (прод): все ручки — 404", async () => {
    vi.stubEnv("LK_API_PROVERKA", "");
    for (const [name, r] of Object.entries(ROUTES)) expect((await r()).status, name).toBe(404);
  });

  it("не задан: страница — 404 (notFound), до любого входа", async () => {
    vi.stubEnv("LK_API_PROVERKA", "");
    const page = (await import("@/app/lk/api-proverka/page")).default;
    await expect(page({ searchParams: Promise.resolve({}) })).rejects.toThrow("NEXT_NOT_FOUND");   // Z177-n47: страница читает ?p=
  });

  it("задан, без входа: ручки — 401", async () => {
    vi.stubEnv("LK_API_PROVERKA", "1");
    for (const [name, r] of Object.entries(ROUTES)) expect((await r()).status, name).toBe(401);
  });

  it("меню: без выключателя пункта нет ни у кого; с ним — у администратора и владельца, не у бухгалтера и агента", () => {
    for (const p of [admin, accountant, agent]) expect(labels(lkItemsFor(p))).not.toContain("Проверка подключения");
    expect(labels(adminItemsFor())).not.toContain("Проверка подключения");
    expect(labels(LK_ITEMS)).not.toContain("Проверка подключения");
    expect(labels(ADMIN_ITEMS)).not.toContain("Проверка подключения");
    expect(labels(lkItemsFor(admin, false, { apiProverka: true }))).toContain("Проверка подключения");
    expect(labels(adminItemsFor({ apiProverka: true }))).toContain("Проверка подключения");
    expect(labels(lkItemsFor(accountant, false, { apiProverka: true }))).not.toContain("Проверка подключения");
    expect(labels(lkItemsFor(agent, false, { apiProverka: true }))).not.toContain("Проверка подключения");
  });

  it("каркас: по умолчанию пункта нет; макеты кабинета и «Админ» спрашивают ту же функцию", () => {
    const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");
    expect(read("components/lk/Shell.tsx")).toMatch(/apiProverka = false/);
    expect(read("app/lk/(kabinet)/layout.tsx")).toMatch(/apiProverka=\{lkApiProverkaOn\(\)\}/);
    // «Админ» берёт пропсы каркаса из одного места — lib/admin/ramka.ts (его же берёт рамка страниц /lab, Z177-q24)
    expect(read("app/admin/(kabinet)/layout.tsx")).toMatch(/<LkShell area="admin" \{\.\.\.adminRamka\(\)\}>/);
    expect(read("lib/admin/ramka.ts")).toMatch(/apiProverka: lkApiProverkaOn\(\)/);
    for (const f of ["app/lk/api-proverka/page.tsx", "lib/lk/api-proverka.ts"]) expect(read(f), f).toMatch(/lkApiProverkaOn\(\)/);
  });

  it("«Остаток» простыми словами: склонение; остаток больше «всего пополнено» — без «25 из 20»", () => {
    expect(planirovok(1)).toBe("планировка");
    expect(planirovok(3)).toBe("планировки");
    expect(planirovok(11)).toBe("планировок");
    expect(planirovok(21)).toBe("планировка");
    expect(planirovok(24)).toBe("планировки");
    expect(limitText({ remaining: 9, total: 10, mode: "test" })).toBe("Осталось 9 планировок из 10. Режим: тестовый.");
    expect(limitText({ remaining: 21, total: 30, mode: "live" })).toBe("Осталась 21 планировка из 30. Режим: рабочий.");
    expect(limitText({ remaining: 25, total: 20, mode: "test" })).toBe("Осталось 25 планировок; всего пополнено 20. Режим: тестовый.");
  });

  it("в коде страницы нет ключа: экран не знает «rl_test_»/«rl_live_»", () => {
    const src = readFileSync(path.join(process.cwd(), "components/lk/ApiProverkaView.tsx"), "utf8");
    expect(src).not.toMatch(/rl_(test|live)_/);
    expect(src).not.toMatch(/[Aa]uthorization|Bearer/);
  });
});

// Z3005 (план Астры, строка 092, О7): выключатель закрывает ВСЁ — страницу, пункт меню (в разметке каркаса, а не только в списке) и каждую операцию консоли, включая «Отчёт в поддержку».
describe("Z3005: при выключенном LK_API_PROVERKA нет страницы, пункта меню и операций консоли", () => {
  // все четыре операции консоли: перебор папок `app/api/lk/api-proverka/*` ниже не даст добавить пятую без проверки выключателя
  const JSON_HEAD = { "content-type": "application/json" };
  const ALL_ROUTES: Record<string, () => Promise<Response>> = {
    ...ROUTES,
    report: () => import("@/app/api/lk/api-proverka/report/route").then((m) => m.POST(new Request("https://x.test/api/lk/api-proverka/report", { method: "POST", headers: JSON_HEAD, body: JSON.stringify({ reportId: "r1" }) }))),
  };
  // всё, что не точное «1», — выключено (в том числе «похожее на да»: «true», «yes», «on», «01», « 1», «1 »)
  const OFF_VALUES = ["", "0", "false", "true", "TRUE", "yes", "on", "01", " 1", "1 ", "2"];

  it("операции консоли найдены перебором папок: ровно limit, plans, report, status — новая без записи здесь краснит тест", () => {
    const dirs = readdirSync(path.join(process.cwd(), "app/api/lk/api-proverka"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort();
    expect(dirs).toEqual(Object.keys(ALL_ROUTES).sort());
  });

  it("каждое значение, кроме точного «1»: все четыре операции — 404 «not_found», ответа API нет", async () => {
    for (const v of OFF_VALUES) {
      vi.stubEnv("LK_API_PROVERKA", v);
      expect(lkApiProverkaOn({ LK_API_PROVERKA: v }), `значение «${v}»`).toBe(false);
      for (const [name, call] of Object.entries(ALL_ROUTES)) {
        const r = await call();
        expect(r.status, `${name} при «${v}»`).toBe(404);
        expect(await r.json(), `${name} при «${v}»`).toEqual({ error: "not_found" });
      }
    }
  });

  it("переменная не задана вовсе (прод): все четыре операции — 404", async () => {
    const prev = process.env.LK_API_PROVERKA;
    delete process.env.LK_API_PROVERKA;
    try {
      for (const [name, call] of Object.entries(ALL_ROUTES)) expect((await call()).status, name).toBe(404);
    } finally {
      if (prev !== undefined) process.env.LK_API_PROVERKA = prev;
    }
  });

  it("контроль: при «1» те же операции доходят до проверки входа (401, не 404) — тест различает «выключено» и «включено»", async () => {
    vi.stubEnv("LK_API_PROVERKA", "1");
    for (const [name, call] of Object.entries(ALL_ROUTES)) expect((await call()).status, name).toBe(401);
  });

  it("страница: при каждом выключающем значении — notFound до входа", async () => {
    const page = (await import("@/app/lk/api-proverka/page")).default;
    for (const v of OFF_VALUES) {
      vi.stubEnv("LK_API_PROVERKA", v);
      await expect(page({ searchParams: Promise.resolve({}) }), `значение «${v}»`).rejects.toThrow("NEXT_NOT_FOUND");
    }
  });

  it("меню: пункта нет у всех ролей, при любых флагах и при остановленной компании, и в разделах «Админ» (с владельцем и без LAB_OPEN)", () => {
    for (const role of ["admin", "accountant", "agent", "company_key"] as const) {
      for (const canTry of [false, true]) for (const canApi of [false, true]) for (const readOnly of [false, true]) {
        const perms = permsOf({ role, staffId: 1, canTry, canApi, readOnly });
        expect(labels(lkItemsFor(perms, readOnly)), `${role} try=${canTry} api=${canApi} stopped=${readOnly}`).not.toContain(PROVERKA_ITEM.label);
        expect(lkItemsFor(perms, readOnly).map((i) => i.href), role).not.toContain(PROVERKA_ITEM.href);
      }
    }
    for (const labOpen of [false, true]) {
      const hrefs = adminSectionsFor({ labOpen }).flatMap((s) => s.items.map((i) => i.href));
      expect(hrefs, `labOpen=${labOpen}`).not.toContain(PROVERKA_ITEM.href);
    }
    // контроль: с выключателем пункт в «Админ» есть, в разделе без заголовка (справка)
    expect(adminSectionsFor({ apiProverka: true }).flatMap((s) => s.items.map((i) => i.href))).toContain(PROVERKA_ITEM.href);
  });

  it("каркас, в самой разметке: без `apiProverka` нет ни ссылки, ни подписи (кабинет и «Админ»); с ним — обе есть", () => {
    const html = (area: "lk" | "admin", extra: Record<string, unknown>) =>
      renderToStaticMarkup(createElement(LkShell, { area, account: { name: "Тест", hint: "кабинет", perms: admin }, exitAction: "/lk/exit", ...extra } as ComponentProps<typeof LkShell>, createElement("p", null, "содержимое")));
    for (const area of ["lk", "admin"] as const) {
      const off = html(area, {});
      expect(off, `${area}: без выключателя`).not.toContain("/lk/api-proverka");
      expect(off, `${area}: без выключателя`).not.toContain("Проверка подключения");
      expect(html(area, { apiProverka: false }), `${area}: false`).not.toContain("/lk/api-proverka");
      const on = html(area, { apiProverka: true });
      expect(on, `${area}: с выключателем`).toContain("/lk/api-proverka");
      expect(on, `${area}: с выключателем`).toContain("Проверка подключения");
    }
  });
});
