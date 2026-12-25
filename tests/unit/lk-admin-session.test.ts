import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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

// Вход владельца формой (дыра 3 проверки API r11, Z130): ключ — в ТЕЛЕ POST, не в адресе; чужой Origin — 403; частота 10 за 10 минут; неверный — 404.
describe("вход владельца: ключ в теле запроса, не в адресе", () => {
  let ipN = 0;
  const ip = () => `203.0.113.${(++ipN % 250) + 1}`;   // у каждого теста свой адрес — счётчики частоты не мешают друг другу
  const post = (key: string | null, extra: { ip?: string; origin?: string; query?: string; body?: string } = {}) =>
    new Request(`https://x.test/admin/enter${extra.query ?? ""}`, {
      method: "POST",
      headers: { "x-forwarded-for": extra.ip ?? ip(), ...(extra.origin ? { origin: extra.origin } : {}) },
      body: extra.body !== undefined ? new URLSearchParams(extra.body) : key === null ? new URLSearchParams() : new URLSearchParams({ o: key }),
    });

  beforeEach(() => { vi.stubEnv("TRIAL_OWN_KEY", KEY); });
  afterEach(() => { vi.unstubAllEnvs(); });

  it("верный ключ в теле → 303 на «Партнёры» и cookie, которую принимает «Админ»; ключа в cookie и в Location нет", async () => {
    const { POST } = await import("@/app/admin/enter/route");
    const r = await POST(post(KEY));
    expect(r.status).toBe(303);
    expect(r.headers.get("location")).toBe("/admin/partners");
    const set = r.headers.get("set-cookie") ?? "";
    expect(set).toMatch(new RegExp(`^${ADMIN_COOKIE}=\\d{10,16}\\.[0-9a-f]{64}; Path=/; HttpOnly; SameSite=Lax; Max-Age=7200`));
    expect(set).not.toContain(KEY);
    expect(r.headers.get("location")).not.toContain(KEY);
    expect(r.headers.get("cache-control")).toBe("no-store");
    expect(r.headers.get("referrer-policy")).toBe("no-referrer");
    const token = adminCookieFromHeader(set.split(";")[0]!);
    expect(verifyAdminToken(token, Date.now())).toBe(true);
  });

  it("неверный, пустой и короткий ключ → 404 без cookie", async () => {
    const { POST } = await import("@/app/admin/enter/route");
    for (const bad of ["z".repeat(40), "", "short", KEY.slice(1)]) {
      const r = await POST(post(bad));
      expect(r.status).toBe(404);
      expect(r.headers.get("set-cookie")).toBeNull();
    }
    const none = await POST(post(null));
    expect(none.status).toBe(404);
    expect(none.headers.get("set-cookie")).toBeNull();
  });

  it("ключ в адресе при POST не принимается: тело пустое, `?o=` верный → 404", async () => {
    const { POST } = await import("@/app/admin/enter/route");
    const r = await POST(post(null, { query: `?o=${KEY}` }));
    expect(r.status).toBe(404);
    expect(r.headers.get("set-cookie")).toBeNull();
  });

  it("GET с верным `?o=` не входит: переход на форму без ключа, cookie нет", async () => {
    const { GET } = await import("@/app/admin/enter/route");
    const r = await GET(new Request(`https://x.test/admin/enter?o=${KEY}`, { headers: { "x-forwarded-for": ip() } }));
    expect(r.status).toBe(303);
    expect(r.headers.get("location")).toBe("/admin/vhod");
    expect(r.headers.get("location")).not.toContain("o=");
    expect(r.headers.get("set-cookie")).toBeNull();
  });

  it("чужой Origin → 403 и cookie нет, даже с верным ключом", async () => {
    const { POST } = await import("@/app/admin/enter/route");
    const r = await POST(post(KEY, { origin: "https://evil.example" }));
    expect(r.status).toBe(403);
    expect(r.headers.get("set-cookie")).toBeNull();
    const own = await POST(post(KEY, { origin: "https://x.test" }));
    expect(own.status).toBe(303);
  });

  it("11-й запрос с адреса за 10 минут → 429 с Retry-After, и верный ключ тоже не проходит (перебор не доходит до проверки)", async () => {
    const { POST } = await import("@/app/admin/enter/route");
    const who = ip();
    for (let i = 0; i < 10; i++) expect((await POST(post("z".repeat(40), { ip: who }))).status).toBe(404);
    const r = await POST(post("z".repeat(40), { ip: who }));
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
    const good = await POST(post(KEY, { ip: who }));
    expect(good.status).toBe(429);
    expect(good.headers.get("set-cookie")).toBeNull();
    expect((await POST(post(KEY, { ip: ip() }))).status).toBe(303);   // другой адрес — свой счёт
  });

  it("слишком большое тело не читаем: 404", async () => {
    const { POST } = await import("@/app/admin/enter/route");
    const r = await POST(post(null, { body: "", ip: ip() }));
    expect(r.status).toBe(404);
    const big = new Request("https://x.test/admin/enter", {
      method: "POST",
      headers: { "x-forwarded-for": ip(), "content-length": "5000" },
      body: new URLSearchParams({ o: KEY }),
    });
    const rb = await POST(big);
    expect(rb.status).toBe(404);
    expect(rb.headers.get("set-cookie")).toBeNull();
  });

  it("страница входа — обычная форма POST на /admin/enter с полем-паролем `o`, вне закрытого макета «Админ»", () => {
    const page = readFileSync("app/admin/vhod/page.tsx", "utf8");
    expect(page).toMatch(/method="post"/);
    expect(page).toMatch(/action="\/admin\/enter"/);
    expect(page).toMatch(/name="o"/);
    expect(page).toMatch(/type="password"/);
    expect(page).not.toMatch(/requireAdmin/);
    expect(page).not.toMatch(/method="get"/i);
    // закрытый макет — в группе (kabinet), форма входа в него не попадает
    expect(readFileSync("app/admin/(kabinet)/layout.tsx", "utf8")).toMatch(/requireAdmin\(\)/);
  });
});
