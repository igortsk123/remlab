import { describe, expect, it } from "vitest";
import cases from "../fixtures/read-errors-cases.json";

// Z195-Э2 (план vyzyvalshchik-01, Астра § 4 п. 8): ошибки чтения — по видам, а не по словам. Те же случаи гоняет Python (`tests/floorplan/test_read_calls.py`):
// таблица кодов одна — `tools/floorplan/rules/read-errors.json`. Главное: 402 и 429 шлюза — не лимит подписки; «rate limit» в тексте без кода — тоже нет.

type Case = {
  name: string;
  in: { via: "api" | "subscription"; status?: number; kind?: string; text?: string };
  code: string; action: string; alarm: string | null; sub_limit: boolean; request_sent?: boolean;
};

describe("Z195-Э2: единые коды ошибок чтения", () => {
  for (const c of cases.cases as Case[]) {
    it(c.name, async () => {
      const { classifyReadError } = await import("@/lib/trial/read-errors");
      const r = classifyReadError(c.in as Parameters<typeof classifyReadError>[0]);
      expect(r.code).toBe(c.code);
      expect(r.action).toBe(c.action);
      expect(r.alarm).toBe(c.alarm);
      expect(r.subLimit).toBe(c.sub_limit);
      expect(r.requestSent).toBe(c.request_sent ?? true);
    });
  }

  it("таблица кодов одна для TS и Python: каждый код случая есть в rules/read-errors.json, и наоборот", async () => {
    const rules = (await import("@/tools/floorplan/rules/read-errors.json")).default as { codes: Record<string, unknown> };
    const used = new Set((cases.cases as Case[]).map((c) => c.code));
    for (const code of used) expect(Object.keys(rules.codes), code).toContain(code);
    for (const code of Object.keys(rules.codes)) expect([...used], `код ${code} без случая в тесте`).toContain(code);
  });
});
