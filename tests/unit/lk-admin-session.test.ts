import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { ADMIN_COOKIE, ADMIN_TTL_MS, adminCookieFromHeader, isAdminRequest, signAdminToken, verifyAdminToken } from "@/lib/admin/session";
import { noMetrikaPath } from "@/lib/metrika";
import { hasOwnChrome } from "@/components/SiteChrome";

// Вход владельца в «Админ» (T-20261223-lk-dizajn, шаг «админка»): подписанный срок в cookie, без базы; без ключа на сервере — пропуска нет.

const KEY = "k".repeat(40);
const ENV = { TRIAL_OWN_KEY: KEY } as unknown as NodeJS.ProcessEnv;
const NOW = 1_800_000_000_000;

describe("вход владельца в «Админ»", () => {
  it("свежая cookie принимается, после срока — нет", () => {
    const t = signAdminToken(NOW, ENV)!;
    expect(verifyAdminToken(t, NOW + 1000, ENV)).toBe(true);
    expect(verifyAdminToken(t, NOW + ADMIN_TTL_MS - 1, ENV)).toBe(true);
    expect(verifyAdminToken(t, NOW + ADMIN_TTL_MS + 1, ENV)).toBe(false);
  });

  it("подделка срока и подписи не проходит", () => {
    const t = signAdminToken(NOW, ENV)!;
    const [until, sig] = t.split(".");
    expect(verifyAdminToken(`${Number(until) + 999_999_999}.${sig}`, NOW, ENV)).toBe(false);
    expect(verifyAdminToken(`${until}.${"0".repeat(64)}`, NOW, ENV)).toBe(false);
    expect(verifyAdminToken(`${until}.${sig!.toUpperCase()}`, NOW, ENV)).toBe(false);
    expect(verifyAdminToken("мусор", NOW, ENV)).toBe(false);
    expect(verifyAdminToken("", NOW, ENV)).toBe(false);
    expect(verifyAdminToken(null, NOW, ENV)).toBe(false);
  });

  it("подпись другим ключом не подходит; ключ короче 32 знаков — пропуска нет ни у кого", () => {
    const other = { TRIAL_OWN_KEY: "z".repeat(40) } as unknown as NodeJS.ProcessEnv;
    expect(verifyAdminToken(signAdminToken(NOW, other), NOW, ENV)).toBe(false);
    const short = { TRIAL_OWN_KEY: "short" } as unknown as NodeJS.ProcessEnv;
    expect(signAdminToken(NOW, short)).toBeNull();
    expect(verifyAdminToken(signAdminToken(NOW, ENV), NOW, short)).toBe(false);
    expect(signAdminToken(NOW, {} as unknown as NodeJS.ProcessEnv)).toBeNull();
  });

  it("cookie не содержит ключа владельца", () => {
    expect(signAdminToken(NOW, ENV)).not.toContain(KEY);
  });

  it("cookie берётся из заголовка запроса среди других", async () => {
    const t = signAdminToken(NOW, ENV)!;
    expect(adminCookieFromHeader(`a=1; ${ADMIN_COOKIE}=${t}; b=2`)).toBe(t);
    expect(adminCookieFromHeader("a=1")).toBeNull();
    expect(adminCookieFromHeader(null)).toBeNull();
    const req = (cookie: string) => new Request("https://x.test/api/admin/partners", { headers: { cookie } });
    const live = async () => false;   // отозванных нет (базы в этом тесте нет)
    expect(await isAdminRequest(req(`${ADMIN_COOKIE}=${t}`), NOW + 5, ENV, live)).toBe(true);
    expect(await isAdminRequest(req("a=1"), NOW + 5, ENV, live)).toBe(false);
    expect(await isAdminRequest(req(`${ADMIN_COOKIE}=${t}`), NOW + 5, ENV, async () => true)).toBe(false);   // вход отозван («Выйти»)
  });
});

describe("свой каркас кабинета", () => {
  it("общая шапка и Метрика не касаются /lk и /admin", () => {
    for (const p of ["/lk", "/lk/zadaniya", "/admin", "/admin/partners"]) {
      expect(hasOwnChrome(p)).toBe(true);
      expect(noMetrikaPath(p)).toBe(true);
    }
    for (const p of ["/", "/calc", "/lkx", "/administrator"]) expect(hasOwnChrome(p)).toBe(false);
    for (const p of ["/admin/vhod"]) {
      expect(hasOwnChrome(p)).toBe(true);
      expect(noMetrikaPath(p)).toBe(true);
    }
  });
});

// Вход в «Админ» по телефону (Z144, TG 5762): ключа владельца в форме нет. Работу входа проверяет `admin-phone-login-db.test.ts` (настоящая база); здесь — только страница.
describe("страница входа в «Админ»: телефон, без ключа", () => {
  it("форма телефона и кода (общая с кабинетом партнёра), вне закрытого макета «Админ»; поля-пароля «ключ владельца» нет", () => {
    const page = readFileSync("app/admin/vhod/page.tsx", "utf8");
    expect(page).toMatch(/<LoginForm[^>]*\badmin\b/);
    expect(page).not.toMatch(/name="o"/);
    expect(page).not.toMatch(/type="password"/);
    expect(page).not.toMatch(/requireAdmin/);
    const form = readFileSync("components/lk/LoginForm.tsx", "utf8");
    expect(form).toMatch(/\/admin\/enter/);
    expect(form).not.toMatch(/ключ владельца/i);
    // закрытый макет — в группе (kabinet), форма входа в него не попадает
    expect(readFileSync("app/admin/(kabinet)/layout.tsx", "utf8")).toMatch(/requireAdmin\(\)/);
  });

  it("ручка входа не принимает ключ владельца: ни ownerKeyMatches, ни поля `o`", () => {
    const route = readFileSync("app/admin/enter/route.ts", "utf8");
    expect(route).not.toMatch(/ownerKeyMatches/);
    expect(route).not.toMatch(/\.get\("o"\)/);
    expect(route).toMatch(/verifyAdminCode\(/);
  });

  it("с входа партнёра есть ход на вход администратора и обратно (Z148: владельцу — один путь от кнопки на /try)", () => {
    const form = readFileSync("components/lk/login/PhoneStep.tsx", "utf8");   // Z4044: ссылка — в общем шаге «Телефон»
    expect(form).toMatch(/otherHref: admin \? "\/lk\/vhod" : "\/admin\/vhod"/);
    expect(form).toMatch(/otherLabel: admin \? PHONE_STEP_TEXT\.otherPartner : PHONE_STEP_TEXT\.otherAdmin/);
    expect(form).toContain('otherPartner: "Вход для партнёров"');
    expect(form).toContain('otherAdmin: "Вход для администратора"');
    expect(readFileSync("components/trial/TryShell.tsx", "utf8")).toMatch(/href="\/lk\/vhod" data-testid="trial-cabinet"/);
  });
});
