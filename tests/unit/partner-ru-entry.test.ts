// API партнёров, П5 (план `.memory_bank/plans/partner-api-01.md`, совет v4 § 7 и § 9): частота запросов на российском входе — по ключу партнёра,
// а не по общей корзине посетителей входа; не больше двух загрузок партнёра разом. Без базы: правила и счётчик в памяти.
import { describe, expect, it } from "vitest";
import { checkLimits, PRESETS } from "@/lib/ratelimit";
import { MemoryCounterStore } from "@/lib/ratelimit/store";
import { rulesFor } from "@/lib/ratelimit/http";
import { partnerRules } from "@/lib/partner-api/http";
import { apiKeyHash } from "@/lib/partner-api/keys";
import { MAX_UPLOADS, takeUploadSlot, uploadsInFlight } from "@/lib/partner-api/uploads";

const KEY_A = `rl_test_${"A".repeat(43)}`;
const KEY_B = `rl_live_${"B".repeat(43)}`;
const ENTRY = "193.187.96.6";
const ru = (extra: Record<string, string> = {}) => new Headers({ host: "ruapi.rem-lab.online", "x-forwarded-for": ENTRY, ...extra });
const direct = (ip = "5.5.5.5") => new Headers({ host: "api.rem-lab.online", "x-forwarded-for": ip });
const LIM = PRESETS.partnerApi("x").rules[0]!.limit;
const T0 = Date.UTC(2026, 11, 23, 12, 0, 0);

describe("частота партнёра: прямой адрес и российский вход", () => {
  it("прямой адрес — ровно как было (по адресу, ключ не влияет)", () => {
    expect(partnerRules(direct(), KEY_A)).toEqual(rulesFor(direct(), "partnerApi").rules);
    expect(partnerRules(direct(), null)).toEqual(PRESETS.partnerApi("5.5.5.5").rules);
  });

  it("российский вход: по отпечатку ключа + общий потолок имени; корзин посетителей и адреса входа нет; ключа в счётчике нет", () => {
    const rules = partnerRules(ru(), KEY_A);
    const keys = rules.map((r) => r.key);
    expect(keys).toContain(`partner-api:key:${apiKeyHash(KEY_A).slice(0, 32)}`);
    expect(keys.some((k) => k.startsWith("ru-agg:"))).toBe(true);
    expect(keys.some((k) => k.includes("ru:none") || k.includes("ru:v:"))).toBe(false);
    expect(keys.join(" ")).not.toContain(ENTRY);
    expect(keys.join(" ")).not.toContain(KEY_A);
    expect(keys.join(" ")).not.toContain(KEY_A.slice(8, 30));
    // код посетителя (страницы) на счёт партнёра не влияет
    expect(partnerRules(ru({ "x-visitor-id": "a".repeat(32) }), KEY_A)).toEqual(rules);
    // без ключа — только общий потолок (дальше 401 без запроса к базе)
    expect(partnerRules(ru(), null).every((r) => r.key.startsWith("ru-agg:"))).toBe(true);
  });

  it("два партнёра через один вход не делят лимит: первый исчерпал — второй проходит; общий потолок имени держит выдуманные ключи", async () => {
    const store = new MemoryCounterStore();
    const hit = (key: string | null) => checkLimits({ paid: false, rules: partnerRules(ru(), key) }, T0, store);
    for (let i = 0; i < LIM; i++) expect((await hit(KEY_A)).ok).toBe(true);
    expect((await hit(KEY_A)).ok).toBe(false);                     // свой предел ключа
    expect((await hit(KEY_B)).ok).toBe(true);                      // другой партнёр — своя корзина
    // общий потолок: сотни разных ключей с одного входа упираются в него
    const cap = partnerRules(ru(), null).find((r) => r.key.startsWith("ru-agg:"))!.limit;
    expect(cap).toBeGreaterThan(LIM);
    let refused = false;
    for (let i = 0; i < cap + 5 && !refused; i++) refused = !(await hit(`rl_test_${String(i).padStart(43, "x")}`)).ok;
    expect(refused).toBe(true);
  });

  it("прежняя беда, которую правка снимает: по корзине посетителей партнёр делил бы лимит со всеми страницами входа", async () => {
    const store = new MemoryCounterStore();
    const visitors = rulesFor(ru(), "partnerApi");                 // как считал бы guard(): ru:none — общая на всех без кода
    expect(visitors.rules.some((r) => r.key.includes("ru:none"))).toBe(true);
    expect(partnerRules(ru(), KEY_A).some((r) => r.key.includes("ru:none"))).toBe(false);
    for (let i = 0; i < LIM * 5; i++) await checkLimits(visitors, T0, store);          // чужие запросы без кода съели общую корзину
    expect((await checkLimits({ paid: false, rules: partnerRules(ru(), KEY_A) }, T0, store)).ok).toBe(true);
  });
});

describe("не больше двух загрузок партнёра разом", () => {
  it("третья — нет места; освобождение — один раз; у другого партнёра свои места", () => {
    expect(MAX_UPLOADS).toBe(2);
    const a1 = takeUploadSlot("p-a")!, a2 = takeUploadSlot("p-a")!;
    expect(a1).toBeTypeOf("function");
    expect(a2).toBeTypeOf("function");
    expect(takeUploadSlot("p-a")).toBeNull();
    const b1 = takeUploadSlot("p-b");
    expect(b1).not.toBeNull();
    a1();
    a1();                                                          // повтор «освободить» не даёт лишнего места
    expect(uploadsInFlight("p-a")).toBe(1);
    const a3 = takeUploadSlot("p-a")!;
    expect(takeUploadSlot("p-a")).toBeNull();
    a2(); a3(); b1!();
    expect(uploadsInFlight("p-a")).toBe(0);
    expect(uploadsInFlight("p-b")).toBe(0);
  });
});
