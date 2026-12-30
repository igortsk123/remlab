import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { adminItemsFor, lkItemsFor, LK_ITEMS, ADMIN_ITEMS } from "@/components/lk/menu";
import { permsOf } from "@/lib/access/roles";
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { limitText, planirovok } from "@/lib/lk/api-proverka-text";

// Z177-n43: «Проверка подключения» кабинета — только тест-сайт. Без `LK_API_PROVERKA=1` страница и все ручки — 404, пункта меню нет ни у партнёра, ни у владельца.
// Без базы: выключатель решает раньше входа; с выключателем и без входа — 401. Права, деньги и ключ — `lk-api-proverka-db.test.ts` (настоящая Postgres).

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
