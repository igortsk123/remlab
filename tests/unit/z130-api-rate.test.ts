import { describe, expect, it } from "vitest";
import { KeyMiss } from "@/lib/partner-api/http";
import { PREDELY_DEFAULT, predelyOf } from "@/lib/partner-api/predely";
import PREDELY from "@/lib/partner-api/predely.json";
import { newApiKey } from "@/lib/partner-api/keys";

// Z130 №5 (директор 28.12): у рабочего ключа есть предел частоты по умолчанию (600 за 10 минут на партнёра, число в predely.json),
// выдуманный ключ запоминается на 30 с, чтобы повтор не ходил в базу. Без базы.

describe("предел частоты по умолчанию", () => {
  it("600 за 10 минут в predely.json, а не в коде; у партнёра без своего числа — оно же; своё число сильнее", () => {
    expect(PREDELY.rate10).toBe(600);
    expect(PREDELY_DEFAULT.rate10).toBe(600);
    expect(predelyOf(null).rate10).toBe(600);
    expect(predelyOf({ api_rate10: null }).rate10).toBe(600);
    expect(predelyOf({ api_rate10: 50 }).rate10).toBe(50);
    expect(PREDELY.max).toBeGreaterThanOrEqual(PREDELY.rate10);
    expect(PREDELY.missKeySec).toBe(30);
  });
});

describe("память о выдуманных ключах", () => {
  const k1 = newApiKey("test").key;
  const k2 = newApiKey("live").key;
  const clock = (t0 = 1_000) => { const c = { t: t0 }; return { c, now: () => c.t }; };
  const size = (m: KeyMiss) => (m as unknown as { m: Map<string, unknown> }).m.size;

  it("помнит ключ до срока, потом забывает", () => {
    const { c, now } = clock();
    const m = new KeyMiss(30_000, 100, now);
    expect(m.has(k1)).toBe(false);
    m.put(k1);
    expect(m.has(k1)).toBe(true);
    c.t += 29_999;
    expect(m.has(k1)).toBe(true);
    c.t += 2;
    expect(m.has(k1)).toBe(false);
    expect(size(m)).toBe(0);
  });

  it("разные ключи не путаются", () => {
    const { now } = clock();
    const m = new KeyMiss(30_000, 100, now);
    m.put(k1);
    expect(m.has(k2)).toBe(false);
    expect(m.has(k1)).toBe(true);
  });

  it("не растёт без конца: перебор выдуманных ключей сбрасывает память при переполнении", () => {
    const { now } = clock();
    const m = new KeyMiss(30_000, 3, now);
    for (let i = 0; i < 10; i++) m.put(newApiKey("test").key);
    expect(size(m)).toBeLessThanOrEqual(3);
  });

  it("срок 0 — память выключена; clear() — забыть всё; в памяти лежит отпечаток, не сам ключ", () => {
    const { now } = clock();
    const off = new KeyMiss(0, 10, now);
    off.put(k1);
    expect(off.has(k1)).toBe(false);
    const m = new KeyMiss(30_000, 10, now);
    m.put(k1);
    expect([...(m as unknown as { m: Map<string, unknown> }).m.keys()].join("|")).not.toContain(k1);
    m.clear();
    expect(m.has(k1)).toBe(false);
  });
});
