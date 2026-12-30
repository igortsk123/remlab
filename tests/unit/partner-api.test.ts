import { describe, expect, it } from "vitest";
import { EXTERNAL_REF_RE, partnerError, partnerPlanView, partnerStatus } from "@/contracts/partner-api";
import { apiKeyHash, bearerKey, KEY_RE, newApiKey } from "@/lib/partner-api/keys";
import { crossedLow, LOW_SHARE, packPrice, TEST_DEFAULT } from "@/lib/partner-api/limit";
import PAKETY from "@/lib/partner-api/pakety.json";

// API партнёров v1, ступень 1 (план `.memory_bank/plans/partner-api-01.md` v4): ключ, лестница пакетов, порог 15 %, статусы и закрытый список полей.
// Ручки и журнал лимита на настоящей Postgres — `partner-api-db.test.ts`.

const hdr = (v: string) => new Headers({ authorization: v });

describe("ключ API партнёра", () => {
  it("rl_live_/rl_test_ + 32 байта base64url (43 знака); в базу — sha256, сам ключ не хранится", () => {
    const a = newApiKey("live");
    const b = newApiKey("test");
    expect(a.key).toMatch(/^rl_live_[A-Za-z0-9_-]{43}$/);
    expect(b.key).toMatch(/^rl_test_[A-Za-z0-9_-]{43}$/);
    expect(a.hash).toBe(apiKeyHash(a.key));
    expect(a.hash).toMatch(/^[0-9a-f]{64}$/);
    expect(a.hash).not.toContain(a.key.slice(8, 20));
    expect(newApiKey("live").key).not.toBe(a.key);
    const fixed = newApiKey("live", (n) => Buffer.alloc(n, 7));
    expect(fixed.key).toBe(`rl_live_${Buffer.alloc(32, 7).toString("base64url")}`);
  });

  it("только `Authorization: Bearer <ключ>` нужного вида; иначе null", () => {
    const { key } = newApiKey("live");
    expect(bearerKey(hdr(`Bearer ${key}`))).toBe(key);
    expect(bearerKey(hdr(`bearer ${key}`))).toBeNull();
    expect(bearerKey(hdr(key))).toBeNull();
    expect(bearerKey(hdr(`Bearer ${key} x`))).toBeNull();
    expect(bearerKey(hdr(`Bearer rl_prod_${key.slice(8)}`))).toBeNull();
    expect(bearerKey(hdr(`Bearer ${key.slice(0, -1)}`))).toBeNull();
    expect(bearerKey(new Headers({ "x-partner-key": key }))).toBeNull();
    expect(KEY_RE.test("rl_test_" + "a".repeat(43))).toBe(true);
  });
});

describe("лимит: пакеты и порог", () => {
  it("цена за штуку — по месячной сетке (правка 5 владельца): 249 → 50 руб.", () => {
    expect([1, 9, 10, 49, 50, 99, 100, 249, 250, 499, 500, 999, 1000, 1999, 2000, 4999, 5000, 9999, 10000, 19999, 20000, 100000].map(packPrice))
      .toEqual([249, 249, 199, 199, 149, 149, 130, 130, 120, 120, 110, 110, 100, 100, 90, 90, 80, 80, 60, 60, 50, 50]);
    expect(() => packPrice(0)).toThrow();
    expect(() => packPrice(1.5)).toThrow();
    expect(TEST_DEFAULT).toBe(10);
    expect(PAKETY.ot[0]!.ot).toBe(1);   // (−) без ступени «от 1» малый пакет остался бы без цены
  });

  it("порог 15 % от последнего пополнения: письмо ровно при переходе через порог", () => {
    expect(LOW_SHARE).toBe(0.15);
    expect(crossedLow(2, 1, 10)).toBe(true);     // 1 ≤ 1,5 < 2
    expect(crossedLow(1, 0, 10)).toBe(false);    // уже было ниже — второго письма нет
    expect(crossedLow(5, 4, 10)).toBe(false);
    expect(crossedLow(16, 15, 100)).toBe(true);
    expect(crossedLow(15, 14, 100)).toBe(false);
    expect(crossedLow(3, 2, 0)).toBe(false);     // пополнений не было — порога нет
  });
});

describe("статус и поля наружу", () => {
  it("статусы /try → партнёру; ошибка — только из закрытого списка", () => {
    expect(["queued", "running", "done", "failed", "cancelled", "expired"].map(partnerStatus))
      .toEqual(["queued", "running", "ready", "failed", "failed", "expired"]);
    expect(partnerError("failed", "not_plan")).toBe("not_plan");
    expect(partnerError("failed", "waiting_capacity")).toBe("internal");
    expect(partnerError("failed", "opus prompt v18 crashed")).toBe("internal");
    expect(partnerError("ready", "not_plan")).toBeNull();
  });

  it("ждало мощности дольше потолка или сутки не взято (`stale`) — партнёру «не успели» (`timeout`), не «наш сбой» (Z120 ❓1)", () => {
    expect(partnerError("failed", "stale")).toBe("timeout");
    expect(partnerError("ready", "stale")).toBeNull();
    expect(partnerError("failed", "constructor")).toBe("internal");   // синоним ищется только среди своих ключей, не по прототипу
    expect(partnerError("failed", null)).toBe("internal");
  });

  it("вид планировки — закрытый список: лишнее поле (версия промпта, модель, стадия) не проходит", () => {
    const ok = { id: "a", externalRef: "r", status: "ready", error: null, createdAt: "t", startedAt: null, finishedAt: null, expiresAt: null, tourUrl: null, furniture: null };
    expect(partnerPlanView.safeParse(ok).success).toBe(true);
    expect(partnerPlanView.safeParse({ ...ok, furniture: undefined }).success).toBe(false);   // `furniture` — всегда в ответе: true, false или null (Z152-n2)
    expect(partnerPlanView.safeParse({ ...ok, startedAt: undefined }).success).toBe(false);   // `startedAt` — всегда в ответе: время или null (Z177-q17)
    expect(partnerPlanView.safeParse({ ...ok, startedAt: "2026-12-30T10:00:00.000Z" }).success).toBe(true);
    expect(partnerPlanView.safeParse({ ...ok, tourUrl: undefined }).success).toBe(false);   // `tourUrl` — всегда в ответе: ссылка или null
    for (const extra of ["promptVersion", "model", "stage", "trace", "confidence"]) {
      expect(partnerPlanView.safeParse({ ...ok, [extra]: "x" }).success).toBe(false);
    }
  });

  it("externalRef — непрозрачный номер: латиница, цифры, _ и -, до 64", () => {
    expect(EXTERNAL_REF_RE.test("ad-123_X")).toBe(true);
    expect(EXTERNAL_REF_RE.test("a".repeat(64))).toBe(true);
    for (const bad of ["", "a".repeat(65), "ivan@mail.ru", "+79991234567", "кв 5", "a/b"]) expect(EXTERNAL_REF_RE.test(bad)).toBe(false);
  });
});
