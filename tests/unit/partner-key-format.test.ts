// API партнёров, приёмка r5 Н4 / K1 (24.12): ключ не того вида (`KEY_RE`) отсекается в `bearerKey` — ДО запроса к базе и без своей корзины частоты
// на российском входе (выдуманные «ключи» не плодят счётчики). Ответ всё равно 401, поэтому без этого теста ослабленная проверка вида не видна.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const seen = vi.hoisted(() => ({ lookups: [] as string[], revoked: [] as string[], known: [] as string[], rules: [] as string[][] }));

vi.mock("@/lib/partner-api/keys", async (orig) => {
  const real = await orig<typeof import("@/lib/partner-api/keys")>();
  return {
    ...real,
    partnerByApiKey: async (key: string) => (seen.lookups.push(key), null),
    apiKeyRevoked: async (key: string) => (seen.revoked.push(key), false),       // Z130 r8: после отказа — «не отозван ли» (тоже база); неверный вид сюда не доходит
    apiKeyKnown: async (key: string) => (seen.known.push(key), false),               // Z130 №5: выдуманный ключ (в таблице нет) — ещё один вопрос, потом запоминаем
  };
});
vi.mock("@/lib/ratelimit", async (orig) => {
  const real = await orig<typeof import("@/lib/ratelimit")>();
  return { ...real, checkLimits: async (set: { rules: { key: string }[] }) => (seen.rules.push(set.rules.map((r) => r.key)), { ok: true }) };
});

const { partnerOf, keyMiss } = await import("@/lib/partner-api/http");
const { newApiKey } = await import("@/lib/partner-api/keys");

const req = (auth: string, host = "ruapi.rem-lab.online") =>
  new Request("https://x/api/partner/v1/plans", { headers: { authorization: auth, host, "x-forwarded-for": "193.187.96.6" } });

describe("ключ не того вида — без запроса к базе и без своей корзины частоты", () => {
  beforeEach(() => {
    process.env.PARTNER_API = "1";
    seen.lookups.length = 0;
    seen.revoked.length = 0;
    seen.known.length = 0;
    keyMiss.clear();
    seen.rules.length = 0;
  });
  afterEach(() => {
    delete process.env.PARTNER_API;
  });

  it("верный вид — ищется в базе (один раз) и считается по своему отпечатку", async () => {
    const { key } = newApiKey("live");
    const r = await partnerOf(req(`Bearer ${key}`));
    expect("res" in r && r.res.status).toBe(401);                                          // в базе его нет (подмена) — 401
    expect(seen.lookups).toEqual([key]);
    expect(seen.revoked).toEqual([key]);                                                   // не нашли — один вопрос «не отозван ли», больше базу не трогаем
    expect(seen.known).toEqual([key]);
    await partnerOf(req(`Bearer ${key}`));                                                 // повтор того же выдуманного ключа — в базу не ходим (Z130 №5)
    expect(seen.lookups).toEqual([key]);
    expect(seen.known).toEqual([key]);
    expect(seen.rules[0]!.some((k) => k.startsWith("partner-api:key:"))).toBe(true);
  });

  const good = newApiKey("test").key;
  it.each([
    ["короче на знак", good.slice(0, -1)],
    ["длиннее на знак", good + "A"],
    ["знак вне base64url (+)", good.slice(0, -1) + "+"],
    ["знак вне base64url (=)", good.slice(0, -1) + "="],
    ["знак вне base64url (.)", good.slice(0, -1) + "."],
    ["знак вне ASCII (é)", good.slice(0, -1) + "é"],
    ["чужая приставка", "rl_prod_" + good.slice(8)],
    ["приставка ключа отчёта (22 знака)", "A".repeat(22)],
    ["ключ админа", "rl_admin_" + good.slice(8)],
  ])("%s → 401, базы не трогаем, корзина — только общий потолок входа", async (_name, key) => {
    const r = await partnerOf(req(`Bearer ${key}`));
    expect("res" in r && r.res.status).toBe(401);
    expect(seen.lookups).toEqual([]);
    expect(seen.revoked).toEqual([]);
    expect(seen.known).toEqual([]);
    expect(seen.rules[0]!.length).toBeGreaterThan(0);
    expect(seen.rules[0]!.every((k) => k.startsWith("ru-agg:"))).toBe(true);
  });
});
