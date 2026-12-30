import { describe, expect, it } from "vitest";
import { HIDDEN, REPORT_MAX_BYTES, TEXT_MAX, buildBody, fitBody, maskText, maskValue, parseReport, secretName, textOf, type ReportIn } from "@/lib/lk/support-scrub";

// Z177-q20: вырезка секретов из отчёта партнёра в поддержку. Подложенный ключ не должен остаться НИГДЕ: ни в пути, ни в теле, ни в ответе, ни в приписке, ни в этапах.
const KEY = "rl_live_" + "A1b2C3d4".repeat(5);
const TOK = "tok" + "Zx9".repeat(12);
const UUID = "0b9e5c1e-3f4a-4a52-9d0f-1c2d3e4f5a6b";

const base = (o: Partial<ReportIn> = {}): ReportIn => ({ reportId: UUID, method: "POST", path: "/api/lk/api-proverka/plans", status: 400, ...o });

describe("вырезка секретов отчёта", () => {
  it("имена полей: key/apiKey/api_key/token/secret/password/code/authorization/cookie/signature/webhookSecret — секретные; обычные — нет", () => {
    for (const n of ["key", "apiKey", "api_key", "Api-Key", "token", "accessToken", "secret", "webhookSecret", "webhook_secret", "password", "code", "authorization", "Authorization", "Cookie", "Set-Cookie", "X-Api-Key", "signature", "phone"]) expect(secretName(n), n).toBe(true);
    for (const n of ["status", "error", "externalRef", "id", "createdAt", "tourUrl", "name", "ms"]) expect(secretName(n), n).toBe(false);
  });

  it("maskText: боевой ключ, Bearer, ?k=, token= в адресе, длинная каша, телефон — «[скрыто]»; uuid и номер планировки остаются", () => {
    const plan = "X_EIuzSZAr4EkL_zROM0uA";
    const s = maskText(`ключ ${KEY} и Bearer ${KEY}; /lk?k=abc123&x=1 и ?token=qwerty ; ${TOK}; +7 (900) 123-45-67; ${UUID}; план ${plan}`);
    expect(s).not.toContain(KEY.slice(8));
    expect(s).not.toContain(TOK);
    expect(s).not.toContain("abc123");
    expect(s).not.toContain("qwerty");
    expect(s).not.toContain("123-45-67");
    expect(s).toContain(UUID);
    expect(s).toContain(plan);
    expect(s).toContain(HIDDEN);
  });

  it("maskValue: секретные поля целиком, вложенные тоже, в массивах; числа и булевы целы", () => {
    const v = maskValue({ a: 1, ok: true, apiKey: KEY, nested: { Authorization: `Bearer ${KEY}`, list: [{ token: "x" }, "рядом " + KEY] }, name: "плана.png" }) as Record<string, unknown>;
    const t = JSON.stringify(v);
    expect(t).not.toContain(KEY.slice(8));
    expect(v.a).toBe(1);
    expect(v.ok).toBe(true);
    expect(v.apiKey).toBe(HIDDEN);
    expect(v.name).toBe("плана.png");
  });

  it("textOf: длинный текст режется с пометкой; base64-картинка не проходит", () => {
    const long = textOf("я".repeat(5000))!;
    expect(long.length).toBeLessThan(TEXT_MAX + 40);
    expect(long).toMatch(/…\[обрезано \d+\]$/);
    const img = textOf("data:image/png;base64," + "A".repeat(3000))!;
    expect(img).not.toContain("A".repeat(50));
    expect(textOf("")).toBeNull();
  });

  it("buildBody: ключ из пути, тела, ответа, приписки, этапов, браузера и версии — нигде не остаётся", () => {
    const b = buildBody(base({
      path: `/api/x?k=${TOK}`, requestBody: { externalRef: "r", apiKey: KEY, note: TOK }, responseText: `{"error":"x","key":"${KEY}"} ${TOK}`,
      stages: [{ name: `этап ${KEY}`, ms: 12.4, ok: true }, { name: "ещё", ms: "x", ok: "да" }, "мусор", null],
      ua: `Mozilla ${KEY}`, note: `помогите, мой ключ ${KEY} не работает`,
    }), `build-${TOK}`);
    const all = JSON.stringify(b);
    expect(all).not.toContain(KEY.slice(8));
    expect(all).not.toContain(TOK);
    expect(b.stages).toEqual([{ name: expect.stringContaining(HIDDEN), ms: 12, ok: true }, { name: "ещё", ms: null, ok: null }]);
    expect(b.note).toContain("помогите");
  });

  it("parseReport: reportId — uuid, метод из списка, путь с «/», код 0–599; всё остальное — понятная ошибка", () => {
    expect(parseReport(base()).ok).toBe(true);
    const bad = (o: Record<string, unknown>) => { const r = parseReport({ ...base(), ...o }); return r.ok ? "ok" : r.error; };
    expect(bad({ reportId: "x" })).toBe("bad_report_id");
    expect(bad({ method: "TRACE" })).toBe("bad_method");
    expect(bad({ path: "api/x" })).toBe("bad_path");
    expect(bad({ status: 700 })).toBe("bad_status");
    expect(bad({ status: "400" })).toBe("bad_status");
    expect(parseReport(null)).toEqual({ ok: false, error: "bad_report_id" });
    expect(bad({ status: 0 })).toBe("ok");
  });

  it("fitBody: запись ≤ 8 КБ; огромный ответ и 100 этапов ужимаются, а не отклоняются", () => {
    const f = fitBody(base({ responseText: "я".repeat(60000), requestBody: { a: "б".repeat(60000) }, stages: Array.from({ length: 100 }, (_, i) => ({ name: `этап-${i}`, ms: i, ok: true })), note: "ы".repeat(900) }), "v1")!;
    expect(f).not.toBeNull();
    expect(f.size).toBeLessThanOrEqual(REPORT_MAX_BYTES);
    expect(f.body.stages.length).toBeLessThanOrEqual(20);
  });
});
