// Z101-Г (Astra v3.6 § 6.2): лимиты русского входа `ruapi.*` — по коду посетителя (X-Visitor-Id, 32 hex), без кода — общая корзина имени,
// плюс общий потолок имени (владелец ❓229: адрес посетителя не передаём). Прямой api и основное имя — без изменений: счёт по адресу.
import { describe, expect, it } from "vitest";
import { checkLimits, PRESETS } from "@/lib/ratelimit";
import { MemoryCounterStore } from "@/lib/ratelimit/store";
import { forwardKey, isRuEntry, limitSubject, rulesFor, visitorId } from "@/lib/ratelimit/http";

const V_A = "a".repeat(32);
const V_B = "b".repeat(32);
const ru = (extra: Record<string, string> = {}, ip = "193.187.96.6") =>
  new Headers({ host: "ruapi.rem-lab.online", "x-forwarded-for": ip, ...extra });
const direct = (extra: Record<string, string> = {}, ip = "5.5.5.5") =>
  new Headers({ host: "api.rem-lab.online", "x-forwarded-for": ip, ...extra });
const T0 = Date.UTC(2026, 11, 21, 12, 0, 0);
const LIM = PRESETS.trialRead("x").rules[0]!.limit;

describe("ruapi: ключ счёта", () => {
  it("русский вход: код посетителя; адрес входа ключом не служит", () => {
    const s = limitSubject(ru({ "x-visitor-id": V_A }));
    expect(s).toMatchObject({ key: `ru:v:${V_A}`, by: "visitor", ru: "ruapi.rem-lab.online" });
    expect(s.key).not.toContain("193.187.96.6");
  });
  it("нет кода или код битый (не 32 hex) — общая корзина имени", () => {
    for (const bad of [undefined, "", "short", "A".repeat(31), "g".repeat(32), `${V_A}0`, "../../etc/passwd/.........."]) {
      const h = ru(bad === undefined ? {} : { "x-visitor-id": bad });
      expect(limitSubject(h)).toMatchObject({ key: "ru:none", by: "none" });
    }
    expect(visitorId(ru({ "x-visitor-id": V_A.toUpperCase() }))).toBe(V_A); // регистр не важен
  });
  it("прямой api и основное имя — по адресу, код не действует (поведение не меняется)", () => {
    expect(limitSubject(direct({ "x-visitor-id": V_A })).key).toBe("5.5.5.5");
    expect(limitSubject(new Headers({ host: "remont-lab.online", "x-forwarded-for": "6.6.6.6" })).key).toBe("6.6.6.6");
    expect(limitSubject(new Headers({ "x-forwarded-for": "6.6.6.6" })).by).toBe("ip");
    expect(isRuEntry(new Headers({ host: "ruapi.rem-lab.online:443" }))).toBe(true);
    expect(isRuEntry(new Headers({ host: "evilruapi.rem-lab.online" }))).toBe(false);
    expect(isRuEntry(new Headers({ host: "ruapi.rem-lab.online.evil.com" }))).toBe(false);
  });
  it("прямой api: правила те же, что у PRESETS (счёт по адресу)", () => {
    for (const p of ["trialRead", "trialUpload", "parseLink", "sendRead"] as const) {
      expect(rulesFor(direct(), p)).toEqual(PRESETS[p]("5.5.5.5"));
    }
  });
  it("сервису кадров уходит ключ посетителя, не адрес входа; на прямом api — адрес как раньше", () => {
    expect(forwardKey(ru({ "x-visitor-id": V_A }))).toBe(`ru:v:${V_A}`);
    expect(forwardKey(ru())).toBe("ru:none");
    expect(forwardKey(direct())).toBe("5.5.5.5");
    expect(forwardKey(new Headers())).toBe("");
    expect(forwardKey(ru({ "x-visitor-id": V_A }))).not.toContain("193.187.96.6");
  });
});

describe("ruapi: счёт", () => {
  it("один посетитель упирается в обычный лимит, другой за тем же адресом входа — нет", async () => {
    const store = new MemoryCounterStore();
    const res = [];
    for (let i = 0; i < LIM + 1; i++) res.push(await checkLimits(rulesFor(ru({ "x-visitor-id": V_A }), "trialRead"), T0, store));
    expect(res.slice(0, LIM).every((r) => r.ok)).toBe(true);
    expect(res[LIM]!.ok).toBe(false);
    expect((await checkLimits(rulesFor(ru({ "x-visitor-id": V_B }), "trialRead"), T0, store)).ok).toBe(true);
  });
  it("без кода — общая корзина с запасом ×5, потом отказ", async () => {
    const store = new MemoryCounterStore();
    let ok = 0;
    for (let i = 0; i < LIM * 5 + 5; i++) if ((await checkLimits(rulesFor(ru(), "trialRead"), T0, store)).ok) ok++;
    expect(ok).toBe(LIM * 5);
  });
  it("перебор выдуманных кодов упирается в общий потолок имени (×20), не в адрес", async () => {
    const store = new MemoryCounterStore();
    let ok = 0;
    for (let i = 0; i < LIM * 20 + 10; i++) {
      const code = i.toString(16).padStart(32, "0");
      if ((await checkLimits(rulesFor(ru({ "x-visitor-id": code }, `10.0.${i % 250}.1`), "trialRead"), T0, store)).ok) ok++;
    }
    expect(ok).toBe(LIM * 20);
  });
  it("платный суточный потолок не расширяется и тот же, что у обычного имени", () => {
    const base = PRESETS.parseLink("x");
    const got = rulesFor(ru({ "x-visitor-id": V_A }), "parseLink");
    expect(got.paid).toBe(true);
    const paid = base.rules.filter((r) => r.key.startsWith("paid:"));
    expect(paid.length).toBeGreaterThan(0);
    for (const p of paid) expect(got.rules).toContainEqual(p);
    expect(got.rules.some((r) => r.key.startsWith("ru-agg:paid:"))).toBe(false);
  });
});
