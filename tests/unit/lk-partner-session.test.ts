import { describe, expect, it } from "vitest";
import { LK_COOKIE, LK_TTL_MS, lkCookieFromHeader, lkSetCookie, signLkToken, verifyLkToken } from "@/lib/lk/session";
import { ADMIN_COOKIE, signAdminToken, verifyAdminToken } from "@/lib/admin/session";

// Cookie входа партнёра в кабинет (кадр 1): чистые функции, без базы.
const ENV = { TRIAL_OWN_KEY: "o".repeat(40) } as unknown as NodeJS.ProcessEnv;
const NOW = 1_800_000_000_000;

describe("вход партнёра: cookie", () => {
  it("подписали — проверили: тот же партнёр; срок — 12 часов", () => {
    const t = signLkToken("kvartiry-24", NOW, ENV)!;
    expect(verifyLkToken(t, NOW + 1000, ENV)).toBe("kvartiry-24");
    expect(verifyLkToken(t, NOW + LK_TTL_MS - 1, ENV)).toBe("kvartiry-24");
    expect(verifyLkToken(t, NOW + LK_TTL_MS + 1, ENV)).toBeNull();
    expect(LK_TTL_MS).toBe(12 * 3600 * 1000);
  });

  it("подмена партнёра, срока или подписи, пустое и мусор — не входят", () => {
    const t = signLkToken("p-one", NOW, ENV)!;
    const [id, until, mac] = t.split(".") as [string, string, string];
    expect(verifyLkToken(`p-two.${until}.${mac}`, NOW, ENV)).toBeNull();
    expect(verifyLkToken(`${id}.${Number(until) + 999999}.${mac}`, NOW, ENV)).toBeNull();
    expect(verifyLkToken(`${id}.${until}.${"0".repeat(64)}`, NOW, ENV)).toBeNull();
    for (const bad of ["", null, undefined, "x", `${id}.${until}`, "..", "p one.1.2"]) expect(verifyLkToken(bad as string, NOW, ENV)).toBeNull();
  });

  it("другая подпись сервера — не входит; нет ключа на сервере (< 32 знаков) — пропуска нет ни у кого", () => {
    const t = signLkToken("p-one", NOW, ENV)!;
    expect(verifyLkToken(t, NOW, { TRIAL_OWN_KEY: "x".repeat(40) } as unknown as NodeJS.ProcessEnv)).toBeNull();
    const none = { TRIAL_OWN_KEY: "короткий" } as unknown as NodeJS.ProcessEnv;
    expect(signLkToken("p-one", NOW, none)).toBeNull();
    expect(verifyLkToken(t, NOW, none)).toBeNull();
  });

  it("id партнёра не по форме — токен не выдаётся", () => {
    for (const bad of ["", "P-One", "a", "x.y", "a b", "-p", "p".repeat(41)]) expect(signLkToken(bad, NOW, ENV)).toBeNull();
  });

  it("cookie владельца партнёру не подходит, и наоборот", () => {
    const owner = signAdminToken(NOW, ENV)!;
    expect(verifyLkToken(owner, NOW, ENV)).toBeNull();
    const partner = signLkToken("p-one", NOW, ENV)!;
    expect(verifyAdminToken(partner, NOW, ENV)).toBe(false);
    expect(LK_COOKIE).not.toBe(ADMIN_COOKIE);
  });

  it("cookie из заголовка; Set-Cookie: HttpOnly, SameSite, срок; выход гасит", () => {
    expect(lkCookieFromHeader(`a=1; ${LK_COOKIE}=abc.def; b=2`)).toBe("abc.def");
    expect(lkCookieFromHeader(`${ADMIN_COOKIE}=zzz`)).toBeNull();
    expect(lkCookieFromHeader(null)).toBeNull();
    const on = lkSetCookie("tok", { NODE_ENV: "production" } as unknown as NodeJS.ProcessEnv);
    expect(on).toContain(`${LK_COOKIE}=tok`);
    expect(on).toMatch(/HttpOnly/);
    expect(on).toMatch(/SameSite=Lax/);
    expect(on).toMatch(/Secure/);
    expect(on).toContain(`Max-Age=${LK_TTL_MS / 1000}`);
    const off = lkSetCookie(null, { NODE_ENV: "development" } as unknown as NodeJS.ProcessEnv);
    expect(off).toContain(`${LK_COOKIE}=;`);
    expect(off).toContain("Max-Age=0");
    expect(off).not.toMatch(/Secure/);
  });
});
