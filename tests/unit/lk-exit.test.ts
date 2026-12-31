import { afterEach, describe, expect, it, vi } from "vitest";
import * as exitRoute from "@/app/lk/exit/route";
import { LK_COOKIE, lkCookieFromHeader, signLkToken, verifyLkToken } from "@/lib/lk/session";

// «Выйти» из кабинета партнёра (Z2848, план Астры №044): разрешённый выход гасит cookie входа и ведёт на вход; чужой источник — 403, cookie цела
// (то же правило, что у «Выйти» владельца `app/admin/exit`: `foreignOrigin`, `lib/http/origin.ts`). Без базы: вход кабинета — подписанная cookie.

const BASE = "https://rem-lab.online";
const post = (headers: Record<string, string> = {}) => exitRoute.POST(new Request(`${BASE}/lk/exit`, { method: "POST", headers }));
/** Значение cookie `lk_partner` из строки Set-Cookie ответа («lk_partner=<значение>; Path=/; …»). */
const setCookieValue = (res: Response): string | null => {
  const sc = res.headers.get("set-cookie");
  if (!sc) return null;
  const m = new RegExp(`^${LK_COOKIE}=([^;]*)`).exec(sc);
  return m ? m[1]! : null;
};

afterEach(() => vi.unstubAllEnvs());

describe("«Выйти» из кабинета: разрешённый выход", () => {
  it("свой Origin: 303 на /lk/vhod, cookie входа погашена (пусто, Max-Age=0, HttpOnly, SameSite=Lax), ответ не кэшируется", async () => {
    const res = await post({ origin: BASE });
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/lk/vhod");
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(setCookieValue(res)).toBe("");
    const sc = res.headers.get("set-cookie")!;
    expect(sc).toMatch(/Max-Age=0/);
    expect(sc).toMatch(/Path=\/(;|$)/);
    expect(sc).toMatch(/HttpOnly/);
    expect(sc).toMatch(/SameSite=Lax/);
  });

  it("после выхода вход не проходит: погашенная cookie пуста, а прежний (настоящий) вход этой подписью не продлевается", async () => {
    vi.stubEnv("TRIAL_OWN_KEY", "k".repeat(48));
    const now = Date.now();
    const token = signLkToken(7, now)!;
    expect(verifyLkToken(token, now)).toBe(7);   // до выхода вход настоящий
    const res = await post({ origin: BASE, cookie: `${LK_COOKIE}=${token}` });
    const after = setCookieValue(res);
    expect(after).toBe("");                       // браузер получил пустую cookie с Max-Age=0 и сам её уберёт
    expect(verifyLkToken(after, now)).toBeNull(); // а пустая/погашенная cookie входом не считается
    expect(lkCookieFromHeader(`${LK_COOKIE}=${after}`)).toBe("");
  });

  it("в production cookie гасится с Secure (как выдавалась при входе)", async () => {
    vi.stubEnv("NODE_ENV", "production");
    expect((await post({ origin: BASE })).headers.get("set-cookie")).toMatch(/; Secure/);
    vi.stubEnv("NODE_ENV", "test");
    expect((await post({ origin: BASE })).headers.get("set-cookie")).not.toMatch(/Secure/);
  });

  it("нет Origin (форма без него, сервер, curl) — выход разрешён, как у владельца", async () => {
    const res = await post();
    expect(res.status).toBe(303);
    expect(setCookieValue(res)).toBe("");
  });

  it("за прокси: Origin сверяется с x-forwarded-host, а не с внутренним адресом запроса", async () => {
    const res = await exitRoute.POST(
      new Request("http://0.0.0.0:3000/lk/exit", { method: "POST", headers: { origin: BASE, "x-forwarded-host": "rem-lab.online", host: "0.0.0.0:3000" } }),
    );
    expect(res.status).toBe(303);
    expect(setCookieValue(res)).toBe("");
  });
});

describe("«Выйти» из кабинета: чужой источник запроса", () => {
  it("чужой Origin: 403, тела входа нет, cookie НЕ гасится, на вход не отправляют", async () => {
    for (const origin of ["https://evil.example", "http://rem-lab.online.evil.example", "https://sub.rem-lab.online", "null"]) {
      const res = await post({ origin, cookie: `${LK_COOKIE}=abc` });
      expect(res.status, origin).toBe(403);
      expect(res.headers.get("set-cookie"), origin).toBeNull();
      expect(res.headers.get("location"), origin).toBeNull();
      expect(res.headers.get("cache-control"), origin).toBe("no-store");
    }
  });

  it("за прокси чужой Origin тоже 403 (проверка идёт по x-forwarded-host)", async () => {
    const res = await exitRoute.POST(
      new Request("http://0.0.0.0:3000/lk/exit", { method: "POST", headers: { origin: "https://evil.example", "x-forwarded-host": "rem-lab.online" } }),
    );
    expect(res.status).toBe(403);
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  it("выйти ссылкой (GET) нельзя: у маршрута только POST", () => {
    expect(Object.keys(exitRoute).filter((k) => /^(GET|HEAD|PUT|PATCH|DELETE)$/.test(k))).toEqual([]);
    expect(typeof exitRoute.POST).toBe("function");
  });
});
