import { describe, expect, it } from "vitest";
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

  it("cookie берётся из заголовка запроса среди других", () => {
    const t = signAdminToken(NOW, ENV)!;
    expect(adminCookieFromHeader(`a=1; ${ADMIN_COOKIE}=${t}; b=2`)).toBe(t);
    expect(adminCookieFromHeader("a=1")).toBeNull();
    expect(adminCookieFromHeader(null)).toBeNull();
    const req = (cookie: string) => new Request("https://x.test/api/admin/partners", { headers: { cookie } });
    expect(isAdminRequest(req(`${ADMIN_COOKIE}=${t}`), NOW + 5, ENV)).toBe(true);
    expect(isAdminRequest(req("a=1"), NOW + 5, ENV)).toBe(false);
  });
});

describe("свой каркас кабинета", () => {
  it("общая шапка и Метрика не касаются /lk и /admin", () => {
    for (const p of ["/lk", "/lk/zadaniya", "/admin", "/admin/partners"]) {
      expect(hasOwnChrome(p)).toBe(true);
      expect(noMetrikaPath(p)).toBe(true);
    }
    for (const p of ["/", "/calc", "/lkx", "/administrator"]) expect(hasOwnChrome(p)).toBe(false);
  });
});
